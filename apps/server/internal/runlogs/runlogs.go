// Package runlogs stores and serves the log lines of pipeline and scraper runs (ADR-0021).
//
// The Processor writes pipeline lines straight into `run_logs`; scraper lines are
// pulled from each scraper's private API by the scraper run tracker and appended here.
package runlogs

import (
	"context"
	"errors"
	"fmt"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// Collection is the MongoDB collection shared with the Processor.
const Collection = "run_logs"

// RetentionDays is how long a line is kept before the TTL index removes it (v0.5 plan Q1).
const RetentionDays = 14

// Kinds of run a line belongs to.
const (
	KindPipeline = "PIPELINE"
	KindScraper  = "SCRAPER"
	// KindArchive lines are written by the archiver service (plan v0.8 section 3.14).
	KindArchive = "ARCHIVE"
)

// Read limits for one request.
const (
	DefaultLimit = 500
	MaxLimit     = 1000
)

// levelRank orders level names so a minimum level can be applied.
var levelRank = map[string]int{"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}

// ErrInvalidQuery reports a malformed cursor, level or limit.
var ErrInvalidQuery = errors.New("invalid run log query")

// ErrDatabaseUnavailable reports a failed MongoDB operation.
var ErrDatabaseUnavailable = errors.New("run log database unavailable")

// Entry is one stored log line.
type Entry struct {
	ID        string         `json:"id"`
	RunID     string         `json:"run_id"`
	Kind      string         `json:"kind"`
	Step      string         `json:"step,omitempty"`
	Attempt   int64          `json:"attempt,omitempty"`
	Target    string         `json:"target,omitempty"`
	At        time.Time      `json:"at"`
	Level     string         `json:"level"`
	Logger    string         `json:"logger,omitempty"`
	Message   string         `json:"message"`
	Fields    map[string]any `json:"fields,omitempty"`
	Exception *string        `json:"exception"`
}

// Query selects lines of one run.
type Query struct {
	RunID    string
	Kind     string
	After    string // hex ObjectID of the last line the caller has; empty reads from the start
	Step     string
	Target   string
	MinLevel string
	Limit    int64
}

// Page is a batch of lines in write order plus the cursor for the next request.
type Page struct {
	Items []Entry `json:"items"`
	// Next is the cursor to send as `after`; it equals the request cursor when no line was returned.
	Next string `json:"next"`
}

// storedEntry is the MongoDB shape written by the Processor and by AppendScraper.
type storedEntry struct {
	ID        bson.ObjectID  `bson:"_id,omitempty"`
	RunID     string         `bson:"run_id"`
	Kind      string         `bson:"kind"`
	Step      string         `bson:"step,omitempty"`
	Attempt   int64          `bson:"attempt,omitempty"`
	Target    string         `bson:"target,omitempty"`
	Seq       int64          `bson:"seq,omitempty"`
	At        time.Time      `bson:"at"`
	Level     string         `bson:"level"`
	Logger    string         `bson:"logger,omitempty"`
	Message   string         `bson:"message"`
	Fields    map[string]any `bson:"fields,omitempty"`
	Exception *string        `bson:"exception"`
}

// ScraperLine is one line pulled from a scraper poll.
type ScraperLine struct {
	Seq       int64
	At        time.Time
	Level     string
	Logger    string
	Message   string
	Fields    map[string]any
	Exception *string
}

// Repository reads and appends run log lines.
type Repository struct {
	collection *mongo.Collection
}

// NewRepository binds the repository to the `run_logs` collection.
func NewRepository(database *mongo.Database) (*Repository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &Repository{collection: database.Collection(Collection)}, nil
}

// EnsureIndexes creates the read-order and TTL indexes; the Processor declares the same ones.
func EnsureIndexes(ctx context.Context, database *mongo.Database) error {
	_, err := database.Collection(Collection).Indexes().CreateMany(ctx, []mongo.IndexModel{
		{Keys: bson.D{{Key: "run_id", Value: 1}, {Key: "_id", Value: 1}}, Options: options.Index().SetName("run_order")},
		{Keys: bson.D{{Key: "at", Value: 1}}, Options: options.Index().SetName("ttl_at").SetExpireAfterSeconds(RetentionDays * 86400)},
	})
	if err != nil {
		return fmt.Errorf("create run log indexes: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	return nil
}

// Validate normalizes the limit and checks the cursor and level.
func (q *Query) Validate() error {
	if q.RunID == "" || (q.Kind != KindPipeline && q.Kind != KindScraper && q.Kind != KindArchive) {
		return fmt.Errorf("%w: run and kind are required", ErrInvalidQuery)
	}
	if q.After != "" {
		if _, err := bson.ObjectIDFromHex(q.After); err != nil {
			return fmt.Errorf("%w: after must be a line id", ErrInvalidQuery)
		}
	}
	if q.MinLevel != "" {
		if _, ok := levelRank[q.MinLevel]; !ok {
			return fmt.Errorf("%w: level must be INFO, WARNING or ERROR", ErrInvalidQuery)
		}
	}
	if q.Limit == 0 {
		q.Limit = DefaultLimit
	}
	if q.Limit < 1 || q.Limit > MaxLimit {
		return fmt.Errorf("%w: limit must be between 1 and %d", ErrInvalidQuery, MaxLimit)
	}
	return nil
}

// levelsFrom returns the level names at or above min.
func levelsFrom(min string) []string {
	levels := make([]string, 0, len(levelRank))
	for name, rank := range levelRank {
		if rank >= levelRank[min] {
			levels = append(levels, name)
		}
	}
	return levels
}

// List returns lines of one run after the cursor, oldest first.
func (r *Repository) List(ctx context.Context, q Query) (Page, error) {
	if err := q.Validate(); err != nil {
		return Page{}, err
	}
	filter := bson.D{{Key: "run_id", Value: q.RunID}, {Key: "kind", Value: q.Kind}}
	if q.After != "" {
		after, _ := bson.ObjectIDFromHex(q.After) // validated above
		filter = append(filter, bson.E{Key: "_id", Value: bson.D{{Key: "$gt", Value: after}}})
	}
	if q.Step != "" {
		filter = append(filter, bson.E{Key: "step", Value: q.Step})
	}
	if q.Target != "" {
		filter = append(filter, bson.E{Key: "target", Value: q.Target})
	}
	if q.MinLevel != "" {
		filter = append(filter, bson.E{Key: "level", Value: bson.D{{Key: "$in", Value: levelsFrom(q.MinLevel)}}})
	}
	cursor, err := r.collection.Find(ctx, filter, options.Find().SetSort(bson.D{{Key: "_id", Value: 1}}).SetLimit(q.Limit))
	if err != nil {
		return Page{}, fmt.Errorf("find run logs: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	var stored []storedEntry
	if err := cursor.All(ctx, &stored); err != nil {
		return Page{}, fmt.Errorf("decode run logs: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	page := Page{Items: make([]Entry, 0, len(stored)), Next: q.After}
	for _, s := range stored {
		page.Items = append(page.Items, Entry{ID: s.ID.Hex(), RunID: s.RunID, Kind: s.Kind, Step: s.Step, Attempt: s.Attempt,
			Target: s.Target, At: s.At.UTC(), Level: s.Level, Logger: s.Logger, Message: s.Message, Fields: s.Fields, Exception: s.Exception})
		page.Next = s.ID.Hex()
	}
	return page, nil
}

// LastScraperSeq returns the highest scraper sequence number stored for a run, or 0.
func (r *Repository) LastScraperSeq(ctx context.Context, runID string) (int64, error) {
	var last storedEntry
	err := r.collection.FindOne(ctx, bson.D{{Key: "run_id", Value: runID}, {Key: "kind", Value: KindScraper}},
		options.FindOne().SetSort(bson.D{{Key: "_id", Value: -1}})).Decode(&last)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return 0, nil
	}
	if err != nil {
		return 0, fmt.Errorf("find last scraper log line: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	return last.Seq, nil
}

// AppendScraper stores lines pulled from a scraper poll under the server run ID.
//
// The target comes from the line's `target_id` field so the API can filter by target.
func (r *Repository) AppendScraper(ctx context.Context, runID string, lines []ScraperLine) error {
	if len(lines) == 0 {
		return nil
	}
	documents := make([]any, 0, len(lines))
	for _, line := range lines {
		target, _ := line.Fields["target_id"].(string)
		documents = append(documents, storedEntry{RunID: runID, Kind: KindScraper, Target: target, Seq: line.Seq, At: line.At.UTC(),
			Level: line.Level, Logger: line.Logger, Message: line.Message, Fields: line.Fields, Exception: line.Exception})
	}
	if _, err := r.collection.InsertMany(ctx, documents); err != nil {
		return fmt.Errorf("insert scraper log lines: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	return nil
}

// LatestLineID returns the ID of the newest stored line of a run, or "" when it has none.
//
// The event watcher compares it between checks to announce new lines of active runs.
func (r *Repository) LatestLineID(ctx context.Context, runID string) (string, error) {
	var line struct {
		ID bson.ObjectID `bson:"_id"`
	}
	err := r.collection.FindOne(ctx, bson.M{"run_id": runID}, options.FindOne().SetSort(bson.D{{Key: "_id", Value: -1}}).SetProjection(bson.M{"_id": 1})).Decode(&line)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return "", nil
	}
	if err != nil {
		return "", fmt.Errorf("find latest run log line: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	return line.ID.Hex(), nil
}

// ArchiveLine is one line the archiver writes for a step of an archive run.
type ArchiveLine struct {
	Step    string
	At      time.Time
	Level   string
	Message string
	Fields  map[string]any
}

// AppendArchive stores one archiver line under the server's archive run ID.
func (r *Repository) AppendArchive(ctx context.Context, runID string, line ArchiveLine) error {
	_, err := r.collection.InsertOne(ctx, storedEntry{RunID: runID, Kind: KindArchive, Step: line.Step, At: line.At.UTC(),
		Level: line.Level, Logger: "archiver", Message: line.Message, Fields: line.Fields})
	if err != nil {
		return fmt.Errorf("insert archive log line: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	return nil
}
