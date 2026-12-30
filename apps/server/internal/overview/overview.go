// Package overview serves the operations overview (plan v0.6 round 3, U2): collected posts over time and the
// recent runs of every scraper and of processing, in one read for the dashboard's first page.
package overview

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"slices"
	"time"

	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

const (
	scraperRuns  = "scraper_runs"
	pipelineRuns = "pipeline_runs"
	// days of the posts-per-day series.
	days = 14
	// recentPerKind keeps a few runs of each kind even when none ran in the last 24 hours.
	recentPerKind = 8
)

// displayZone is the dashboard's display timezone (UTC+7); days of the series are local days.
var displayZone = time.FixedZone("UTC+7", 7*60*60)

// Posts sums the posts scrapers published, by the start time of their runs.
type Posts struct {
	Last24h     int64 `json:"last_24h"`
	Previous24h int64 `json:"previous_24h"`
	Last7d      int64 `json:"last_7d"`
}

// DayPosts is the posts one source published on one local day.
type DayPosts struct {
	Day    string `json:"day"`
	Source string `json:"source"`
	Posts  int64  `json:"posts"`
}

// RunError is a run's error code and message.
type RunError struct {
	Code    string `bson:"code" json:"code"`
	Message string `bson:"message" json:"message"`
}

// Run is one scraper or processing run, reduced to what the overview shows.
type Run struct {
	Type        string     `json:"type"`
	ID          string     `json:"id"`
	Source      string     `json:"source,omitempty"`
	Kind        string     `json:"kind,omitempty"`
	Trigger     string     `json:"trigger"`
	Status      string     `json:"status"`
	Health      *string    `json:"health,omitempty"`
	RequestedAt time.Time  `json:"requested_at"`
	StartedAt   *time.Time `json:"started_at"`
	FinishedAt  *time.Time `json:"finished_at"`
	// Worked is how long the steps of a processing run ran; nil for scraper runs.
	*model.Worked
	Posts      *int64    `json:"posts,omitempty"`
	FailedStep string    `json:"failed_step,omitempty"`
	Error      *RunError `json:"error"`
}

// Overview is the response of `GET /api/v1/admin/overview`.
type Overview struct {
	Posts       Posts      `json:"posts"`
	PostsPerDay []DayPosts `json:"posts_per_day"`
	Runs        []Run      `json:"runs"`
	GeneratedAt time.Time  `json:"generated_at"`
}

// Repository reads scraper and pipeline runs; it never writes.
type Repository struct {
	database *mongo.Database
}

// NewRepository binds the repository to a database without I/O.
func NewRepository(database *mongo.Database) (*Repository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &Repository{database: database}, nil
}

// scraperRow is the projection of a scraper run.
type scraperRow struct {
	ID          string     `bson:"_id"`
	Source      string     `bson:"source"`
	Trigger     string     `bson:"trigger"`
	Queued      bool       `bson:"queued"`
	Status      string     `bson:"status"`
	Health      *string    `bson:"health_status"`
	RequestedAt time.Time  `bson:"requested_at"`
	StartedAt   *time.Time `bson:"started_at"`
	FinishedAt  *time.Time `bson:"finished_at"`
	Counts      struct {
		ItemsPublished int64 `bson:"items_published"`
	} `bson:"counts"`
	Error *RunError `bson:"error"`
}

// pipelineRow is the projection of a pipeline run.
type pipelineRow struct {
	ID          string       `bson:"_id"`
	Kind        string       `bson:"kind"`
	Trigger     string       `bson:"trigger"`
	Status      string       `bson:"status"`
	RequestedAt time.Time    `bson:"requested_at"`
	StartedAt   *time.Time   `bson:"started_at"`
	FinishedAt  *time.Time   `bson:"finished_at"`
	Error       *RunError    `bson:"error"`
	Steps       []model.Step `bson:"steps"`
}

// Load builds the overview at now.
func (r *Repository) Load(ctx context.Context, now time.Time) (Overview, error) {
	result := Overview{GeneratedAt: now, PostsPerDay: []DayPosts{}, Runs: []Run{}}
	since := now.Add(-days * 24 * time.Hour)
	var posted []scraperRow
	if err := r.find(ctx, scraperRuns, bson.M{"started_at": bson.M{"$gte": since}}, nil, 0, &posted); err != nil {
		return Overview{}, err
	}
	result.Posts, result.PostsPerDay = postsOf(posted, now)
	scrapers, err := recent[scraperRow](ctx, r, scraperRuns, now)
	if err != nil {
		return Overview{}, err
	}
	pipelines, err := recent[pipelineRow](ctx, r, pipelineRuns, now)
	if err != nil {
		return Overview{}, err
	}
	seen := map[string]bool{}
	for _, row := range scrapers {
		if seen[row.ID] {
			continue
		}
		seen[row.ID] = true
		posts := row.Counts.ItemsPublished
		if row.Queued {
			row.Trigger = "QUEUE" // Crawl queue batches are stored as SCHEDULED (ADR-0057).
		}
		result.Runs = append(result.Runs, Run{Type: "scraper", ID: row.ID, Source: row.Source, Trigger: row.Trigger, Status: row.Status, Health: row.Health,
			RequestedAt: row.RequestedAt.UTC(), StartedAt: utc(row.StartedAt), FinishedAt: utc(row.FinishedAt), Posts: &posts, Error: row.Error})
	}
	for _, row := range pipelines {
		if seen[row.ID] {
			continue
		}
		seen[row.ID] = true
		worked := model.WorkedTime(row.Steps)
		run := Run{Type: "pipeline", Worked: &worked, ID: row.ID, Kind: row.Kind, Trigger: row.Trigger, Status: row.Status,
			RequestedAt: row.RequestedAt.UTC(), StartedAt: utc(row.StartedAt), FinishedAt: utc(row.FinishedAt), Error: row.Error}
		for _, step := range row.Steps {
			if step.Status == "FAILED" || step.Status == "UNKNOWN" || step.Status == "CANCELLED" {
				run.FailedStep = string(step.Name)
				break
			}
		}
		result.Runs = append(result.Runs, run)
	}
	slices.SortFunc(result.Runs, func(a, b Run) int { return b.RequestedAt.Compare(a.RequestedAt) })
	return result, nil
}

// activeStatuses are run statuses still in progress; such runs are shown whatever their age.
var activeStatuses = bson.A{"QUEUED", "RUNNING", "PAUSE_REQUESTED", "PAUSED", "RESUME_REQUESTED", "CANCEL_REQUESTED"}

// recent reads runs requested in the last 24 hours or still active, plus the newest few, newest first.
// Rows may repeat; the caller drops duplicates by ID.
func recent[T any](ctx context.Context, r *Repository, collection string, now time.Time) ([]T, error) {
	newestFirst := bson.D{{Key: "requested_at", Value: -1}}
	var rows []T
	filter := bson.M{"$or": bson.A{bson.M{"requested_at": bson.M{"$gte": now.Add(-24 * time.Hour)}}, bson.M{"status": bson.M{"$in": activeStatuses}}}}
	if err := r.find(ctx, collection, filter, newestFirst, 200, &rows); err != nil {
		return nil, err
	}
	var newest []T
	if err := r.find(ctx, collection, bson.M{}, newestFirst, recentPerKind, &newest); err != nil {
		return nil, err
	}
	return append(rows, newest...), nil
}

// find runs one query into a slice.
func (r *Repository) find(ctx context.Context, collection string, filter bson.M, sort bson.D, limit int64, into any) error {
	opts := options.Find()
	if sort != nil {
		opts.SetSort(sort)
	}
	if limit > 0 {
		opts.SetLimit(limit)
	}
	cursor, err := r.database.Collection(collection).Find(ctx, filter, opts)
	if err != nil {
		return fmt.Errorf("read %s: %w", collection, err)
	}
	if err := cursor.All(ctx, into); err != nil {
		return fmt.Errorf("decode %s: %w", collection, err)
	}
	return nil
}

// postsOf sums published posts by window and by local day and source.
func postsOf(rows []scraperRow, now time.Time) (Posts, []DayPosts) {
	var posts Posts
	perDay := map[[2]string]int64{}
	for _, row := range rows {
		if row.StartedAt == nil {
			continue
		}
		age := now.Sub(*row.StartedAt)
		items := row.Counts.ItemsPublished
		switch {
		case age < 24*time.Hour:
			posts.Last24h += items
		case age < 48*time.Hour:
			posts.Previous24h += items
		}
		if age < 7*24*time.Hour {
			posts.Last7d += items
		}
		perDay[[2]string{row.StartedAt.In(displayZone).Format(time.DateOnly), row.Source}] += items
	}
	series := make([]DayPosts, 0, len(perDay))
	for key, count := range perDay {
		series = append(series, DayPosts{Day: key[0], Source: key[1], Posts: count})
	}
	slices.SortFunc(series, func(a, b DayPosts) int {
		if a.Day != b.Day {
			return compare(a.Day, b.Day)
		}
		return compare(a.Source, b.Source)
	})
	return posts, series
}

// compare orders two strings.
func compare(a, b string) int {
	switch {
	case a < b:
		return -1
	case a > b:
		return 1
	}
	return 0
}

// utc normalizes an optional time.
func utc(value *time.Time) *time.Time {
	if value == nil {
		return nil
	}
	at := value.UTC()
	return &at
}

// Handler serves the overview.
type Handler struct {
	repository *Repository
	logger     *slog.Logger
	now        func() time.Time
}

// NewHandler wires the handler.
func NewHandler(repository *Repository, logger *slog.Logger) (*Handler, error) {
	if repository == nil || logger == nil {
		return nil, errors.New("overview repository and logger are required")
	}
	return &Handler{repository: repository, logger: logger, now: time.Now}, nil
}

// Get returns the overview.
func (h *Handler) Get(c *gin.Context) {
	overview, err := h.repository.Load(c.Request.Context(), h.now().UTC())
	if err != nil {
		h.logger.ErrorContext(c.Request.Context(), "load overview failed", "error", err)
		httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable, "The database is temporarily unavailable.", nil)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, overview)
}
