package backupworker

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"sort"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/backupwire"
	"github.com/giakiet05/thesis/apps/server/internal/runlogs"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// Store is the MongoDB access the steps need beyond the dump tools.
type Store interface {
	// MongoSize measures every collection of the database.
	MongoSize(ctx context.Context) (backupwire.MongoSize, error)
	// ProtectedMediaKeys returns object keys of images whose items are evidence of open trends.
	ProtectedMediaKeys(ctx context.Context) (map[string]bool, error)
	// SaveStorageStats stores one MEASURE result.
	SaveStorageStats(ctx context.Context, stats backupwire.StorageStats) error
}

// LogSink records the lines of a running job.
type LogSink interface {
	// Log writes one line; failures are reported to the process log, never to the job.
	Log(ctx context.Context, runID string, step backupwire.StepType, level, message string, fields map[string]any)
}

// MongoStore implements Store on the application database.
type MongoStore struct {
	database *mongo.Database
}

// NewMongoStore binds the store to a database without I/O.
func NewMongoStore(database *mongo.Database) (*MongoStore, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &MongoStore{database: database}, nil
}

// closedTrendStatuses are trend statuses whose topics no longer need local images.
var closedTrendStatuses = bson.A{"ENDED", "DISMISSED"}

// shownDocumentFields are the topic fields naming the posts its pages show.
var shownDocumentFields = []string{"representative_document_ids", "sample_document_ids", "anchor_document_ids", "engagement.top_document_ids",
	"analysis.selected_posts.document_id", "facets.representative_document_ids"}

// MongoSize reads `$collStats` storage statistics of every collection, largest first.
//
// Errors: list or aggregation failures.
func (s *MongoStore) MongoSize(ctx context.Context) (backupwire.MongoSize, error) {
	names, err := s.database.ListCollectionNames(ctx, bson.M{"type": "collection"})
	if err != nil {
		return backupwire.MongoSize{}, fmt.Errorf("list collections: %w", err)
	}
	var total backupwire.MongoSize
	for _, name := range names {
		cursor, err := s.database.Collection(name).Aggregate(ctx, mongo.Pipeline{{{Key: "$collStats", Value: bson.M{"storageStats": bson.M{}}}}})
		if err != nil {
			return backupwire.MongoSize{}, fmt.Errorf("collStats %s: %w", name, err)
		}
		var rows []struct {
			Storage struct {
				Count       int64 `bson:"count"`
				Size        int64 `bson:"size"`
				StorageSize int64 `bson:"storageSize"`
				IndexSize   int64 `bson:"totalIndexSize"`
			} `bson:"storageStats"`
		}
		if err := cursor.All(ctx, &rows); err != nil {
			return backupwire.MongoSize{}, fmt.Errorf("decode collStats %s: %w", name, err)
		}
		size := backupwire.CollectionSize{Name: name}
		for _, row := range rows {
			size.Documents += row.Storage.Count
			size.DataBytes += row.Storage.Size
			size.StorageBytes += row.Storage.StorageSize
			size.IndexBytes += row.Storage.IndexSize
		}
		total.Collections = append(total.Collections, size)
		total.DataBytes += size.DataBytes
		total.StorageBytes += size.StorageBytes
		total.IndexBytes += size.IndexBytes
	}
	sort.Slice(total.Collections, func(i, j int) bool { return total.Collections[i].StorageBytes > total.Collections[j].StorageBytes })
	return total, nil
}

// ProtectedMediaKeys follows open trends (every namespace, to stay conservative) to the documents their
// topics show, then to every observation of the evidence items, and collects the stored image keys.
//
// Errors: query failures.
func (s *MongoStore) ProtectedMediaKeys(ctx context.Context) (map[string]bool, error) {
	var topics bson.A
	if err := s.database.Collection("trends").Distinct(ctx, "topic_id",
		bson.M{"status": bson.M{"$nin": closedTrendStatuses}}).Decode(&topics); err != nil {
		return nil, fmt.Errorf("read topics of open trends: %w", err)
	}
	ids := bson.A{}
	if len(topics) > 0 {
		for _, field := range shownDocumentFields {
			var documents bson.A
			if err := s.database.Collection("topics").Distinct(ctx, field, bson.M{"_id": bson.M{"$in": topics}}).Decode(&documents); err != nil {
				return nil, fmt.Errorf("read %s of open trends: %w", field, err)
			}
			ids = append(ids, documents...)
		}
	}
	keys := map[string]bool{}
	if len(ids) == 0 {
		return keys, nil
	}
	var items bson.A
	if err := s.database.Collection("item_documents").Distinct(ctx, "content_item_id", bson.M{"_id": bson.M{"$in": ids}}).Decode(&items); err != nil {
		return nil, fmt.Errorf("read evidence items: %w", err)
	}
	if len(items) == 0 {
		return keys, nil
	}
	var values bson.A
	if err := s.database.Collection("item_observations").Distinct(ctx, "content.media.storage.object_key",
		bson.M{"content_item_id": bson.M{"$in": items}}).Decode(&values); err != nil {
		return nil, fmt.Errorf("read evidence image keys: %w", err)
	}
	for _, value := range values {
		if key, ok := value.(string); ok && key != "" {
			keys[key] = true
		}
	}
	return keys, nil
}

// SaveStorageStats upserts one measurement by run ID, so a retried step replaces its own row.
func (s *MongoStore) SaveStorageStats(ctx context.Context, stats backupwire.StorageStats) error {
	_, err := s.database.Collection(backupwire.StorageStatsCollection).ReplaceOne(ctx, bson.M{"_id": stats.ID}, stats,
		options.Replace().SetUpsert(true))
	if err != nil {
		return fmt.Errorf("save storage stats: %w", err)
	}
	return nil
}

// RunLogSink writes job lines to `run_logs` (ADR-0021) and mirrors them to the process log.
type RunLogSink struct {
	logs   *runlogs.Repository
	logger *slog.Logger
	now    func() time.Time
}

// NewRunLogSink wires the sink; logs may be nil to log to stdout only (tests).
func NewRunLogSink(logs *runlogs.Repository, logger *slog.Logger) *RunLogSink {
	return &RunLogSink{logs: logs, logger: logger, now: time.Now}
}

// Log mirrors the line to slog, then stores it under the run ID.
func (s *RunLogSink) Log(ctx context.Context, runID string, step backupwire.StepType, level, message string, fields map[string]any) {
	attrs := []any{"run_id", runID, "step", string(step)}
	for key, value := range fields {
		attrs = append(attrs, key, value)
	}
	switch level {
	case "ERROR":
		s.logger.ErrorContext(ctx, message, attrs...)
	case "WARNING":
		s.logger.WarnContext(ctx, message, attrs...)
	default:
		s.logger.InfoContext(ctx, message, attrs...)
	}
	if s.logs == nil {
		return
	}
	// A cancelled job context must not lose its final lines.
	writeCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 5*time.Second)
	defer cancel()
	if err := s.logs.AppendBackup(writeCtx, runID, runlogs.BackupLine{Step: string(step), At: s.now(), Level: level, Message: message, Fields: fields}); err != nil {
		s.logger.WarnContext(ctx, "store backup log line failed", "run_id", runID, "error", err)
	}
}
