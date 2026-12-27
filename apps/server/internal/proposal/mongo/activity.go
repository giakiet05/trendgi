package proposalmongo

import (
	"context"
	"errors"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/proposal/model"
	scrapermodel "github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// Collections the expiry sweep reads; the Processor and the scraper module own them.
const (
	topicsCollection       = "topics"
	pipelineRunsCollection = "pipeline_runs"
	scraperRunsCollection  = "scraper_runs"
	observationsCollection = "item_observations"
	assignmentsCollection  = "topic_assignments"
)

// Activity reads topic, crawl and processing state for the keyword expiry sweep without writing anything.
type Activity struct{ database *mongo.Database }

// NewActivity binds the database without performing I/O; a nil database fails.
func NewActivity(database *mongo.Database) (*Activity, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &Activity{database: database}, nil
}

// TopicsLastSeen returns `last_seen_at` of the given live topics (no namespace); missing topics are absent.
func (a *Activity) TopicsLastSeen(ctx context.Context, topicIDs []string) (map[string]time.Time, error) {
	seen := make(map[string]time.Time, len(topicIDs))
	if len(topicIDs) == 0 {
		return seen, nil
	}
	cursor, err := a.database.Collection(topicsCollection).Find(ctx, bson.M{"_id": bson.M{"$in": topicIDs}, "namespace": nil},
		options.Find().SetProjection(bson.M{"last_seen_at": 1}))
	if err != nil {
		return nil, classify(ctx, "find topics", err)
	}
	var rows []struct {
		ID         string    `bson:"_id"`
		LastSeenAt time.Time `bson:"last_seen_at"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, classify(ctx, "decode topics", err)
	}
	for _, row := range rows {
		seen[row.ID] = row.LastSeenAt
	}
	return seen, nil
}

// ProcessedUntil returns the start of the newest completed live processing run.
//
// Items crawled before that start have been ingested and assigned to topics, so their crawls can be judged.
// Backtest runs (with a topic namespace) are ignored. Returns nil when no such run exists.
func (a *Activity) ProcessedUntil(ctx context.Context) (*time.Time, error) {
	var run struct {
		StartedAt *time.Time `bson:"started_at"`
	}
	err := a.database.Collection(pipelineRunsCollection).FindOne(ctx, bson.M{
		"status": "COMPLETED", "parameters": bson.M{"$ne": nil}, "started_at": bson.M{"$ne": nil},
		"$or": bson.A{bson.M{"parameters.topic_namespace": bson.M{"$exists": false}}, bson.M{"parameters.topic_namespace": nil}},
	}, options.FindOne().SetSort(bson.D{{Key: "started_at", Value: -1}}).SetProjection(bson.M{"started_at": 1})).Decode(&run)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return nil, nil
	}
	if err != nil {
		return nil, classify(ctx, "find latest processing run", err)
	}
	return run.StartedAt, nil
}

// IsLivePipelineRun reports whether runID is a completed live processing run without a backtest topic namespace.
func (a *Activity) IsLivePipelineRun(ctx context.Context, runID string) (bool, error) {
	count, err := a.database.Collection(pipelineRunsCollection).CountDocuments(ctx, bson.M{
		"_id": runID,
		"$or": bson.A{
			bson.M{"parameters.topic_namespace": bson.M{"$exists": false}},
			bson.M{"parameters.topic_namespace": nil},
			bson.M{"parameters.topic_namespace": ""},
		},
	})
	if err != nil {
		return false, classify(ctx, "check live pipeline run", err)
	}
	return count > 0, nil
}

// FinishedCrawls returns completed runs of a source that finished in (after, until], oldest first.
func (a *Activity) FinishedCrawls(ctx context.Context, source scrapermodel.Source, after time.Time, until time.Time) ([]model.Crawl, error) {
	cursor, err := a.database.Collection(scraperRunsCollection).Find(ctx, bson.M{
		"source": source, "status": scrapermodel.RunCompleted, "started_at": bson.M{"$ne": nil},
		"finished_at": bson.M{"$gt": after, "$lte": until},
	}, options.Find().SetSort(bson.D{{Key: "finished_at", Value: 1}}).SetProjection(bson.M{"started_at": 1, "finished_at": 1, "input.targets": 1}))
	if err != nil {
		return nil, classify(ctx, "find finished crawls", err)
	}
	var rows []scrapermodel.ScraperRun
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, classify(ctx, "decode finished crawls", err)
	}
	crawls := make([]model.Crawl, 0, len(rows))
	for _, row := range rows {
		queries := map[string]bool{}
		for _, target := range row.Input.Targets {
			if target.Query != "" {
				queries[target.Query] = true
			}
		}
		crawls = append(crawls, model.Crawl{ID: row.ID, StartedAt: *row.StartedAt, FinishedAt: *row.FinishedAt, Queries: queries})
	}
	return crawls, nil
}

// TopicHits counts distinct items one keyword's crawl collected that are now members of the topic.
//
// `collected_at` is stored as an ISO string by the Processor; both string and date values are matched.
func (a *Activity) TopicHits(ctx context.Context, source scrapermodel.Source, query string, crawl model.Crawl, topicID string) (int64, error) {
	start, end := crawl.StartedAt.UTC(), crawl.FinishedAt.UTC()
	window := bson.A{
		bson.M{"collected_at": bson.M{"$gte": start, "$lte": end}},
		bson.M{"collected_at": bson.M{"$gte": isoString(start), "$lte": isoString(end.Add(time.Second))}},
	}
	var itemIDs []string
	err := a.database.Collection(observationsCollection).Distinct(ctx, "content_item_id",
		bson.M{"source": source, "discovery.query": query, "$or": window}).Decode(&itemIDs)
	if err != nil {
		return 0, classify(ctx, "find keyword crawl items", err)
	}
	if len(itemIDs) == 0 {
		return 0, nil
	}
	var members []string
	err = a.database.Collection(assignmentsCollection).Distinct(ctx, "content_item_id",
		bson.M{"topic_id": topicID, "namespace": nil, "content_item_id": bson.M{"$in": itemIDs}}).Decode(&members)
	if err != nil {
		return 0, classify(ctx, "count keyword topic hits", err)
	}
	return int64(len(members)), nil
}

// isoString formats a time the way the Processor stores `collected_at`, so string ranges compare correctly.
func isoString(value time.Time) string {
	return value.UTC().Format("2006-01-02T15:04:05")
}

// PendingProposals returns every live PENDING proposal, oldest first.
func (r *Repository) PendingProposals(ctx context.Context) ([]model.KeywordProposal, error) {
	cursor, err := r.collection.Find(ctx, bson.M{"status": model.StatusPending, "namespace": nil}, options.Find().SetSort(bson.D{{Key: "created_at", Value: 1}, {Key: "_id", Value: 1}}))
	if err != nil {
		return nil, classify(ctx, "list pending keyword proposals", err)
	}
	items := []model.KeywordProposal{}
	if err := cursor.All(ctx, &items); err != nil {
		return nil, classify(ctx, "decode pending keyword proposals", err)
	}
	return items, nil
}

// ExpiredProposals returns every live EXPIRED (archived) proposal, oldest decided first, for retention cleanup.
func (r *Repository) ExpiredProposals(ctx context.Context) ([]model.KeywordProposal, error) {
	cursor, err := r.collection.Find(ctx, bson.M{"status": model.StatusExpired, "namespace": nil}, options.Find().SetSort(bson.D{{Key: "decided_at", Value: 1}, {Key: "_id", Value: 1}}))
	if err != nil {
		return nil, classify(ctx, "list expired keyword proposals", err)
	}
	items := []model.KeywordProposal{}
	if err := cursor.All(ctx, &items); err != nil {
		return nil, classify(ctx, "decode expired keyword proposals", err)
	}
	return items, nil
}
