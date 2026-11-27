package archive

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/archivewire"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// Collections of the archive module.
const (
	SettingsCollection = "archive_settings"
	RunsCollection     = "archive_runs"
	settingsID         = "archive"
)

// EnsureIndexes creates the run indexes: one active run, one run per scheduled slot, newest-first listing.
//
// Errors: index creation failures.
func EnsureIndexes(ctx context.Context, database *mongo.Database) error {
	_, err := database.Collection(RunsCollection).Indexes().CreateMany(ctx, []mongo.IndexModel{
		{Keys: bson.D{{Key: "lock", Value: 1}}, Options: options.Index().SetName("one_active").SetUnique(true).
			SetPartialFilterExpression(bson.M{"lock": bson.M{"$exists": true}})},
		{Keys: bson.D{{Key: "scheduled_for", Value: 1}}, Options: options.Index().SetName("one_per_slot").SetUnique(true).
			SetPartialFilterExpression(bson.M{"scheduled_for": bson.M{"$exists": true}})},
		{Keys: bson.D{{Key: "created_at", Value: -1}}, Options: options.Index().SetName("newest_first")},
	})
	if err != nil {
		return fmt.Errorf("create archive run indexes: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	_, err = database.Collection(archivewire.StorageStatsCollection).Indexes().CreateOne(ctx,
		mongo.IndexModel{Keys: bson.D{{Key: "at", Value: 1}}, Options: options.Index().SetName("at")})
	if err != nil {
		return fmt.Errorf("create storage stats index: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	return nil
}

// Repository stores settings, runs and reads storage statistics.
type Repository struct {
	settings *mongo.Collection
	runs     *mongo.Collection
	stats    *mongo.Collection
}

// NewRepository binds the repository to a database without I/O.
func NewRepository(database *mongo.Database) (*Repository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &Repository{settings: database.Collection(SettingsCollection), runs: database.Collection(RunsCollection),
		stats: database.Collection(archivewire.StorageStatsCollection)}, nil
}

// storedSettings is the single settings document.
type storedSettings struct {
	ID       string `bson:"_id"`
	Settings `bson:",inline"`
}

// CurrentSettings returns the stored settings, seeding defaults (revision 1) on first read.
func (r *Repository) CurrentSettings(ctx context.Context, defaults Settings, now time.Time) (Settings, error) {
	seed := defaults
	seed.Revision, seed.UpdatedAt = 1, now
	var stored storedSettings
	err := r.settings.FindOneAndUpdate(ctx, bson.M{"_id": settingsID}, bson.M{"$setOnInsert": seed},
		options.FindOneAndUpdate().SetUpsert(true).SetReturnDocument(options.After)).Decode(&stored)
	if err != nil {
		return Settings{}, fmt.Errorf("read archive settings: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	stored.UpdatedAt = stored.UpdatedAt.UTC()
	return stored.Settings, nil
}

// UpdateSettings replaces the settings when they are still at expectedRevision.
//
// Errors: ErrRevisionConflict when another change landed first.
func (r *Repository) UpdateSettings(ctx context.Context, expectedRevision int64, next Settings) error {
	result, err := r.settings.UpdateOne(ctx, bson.M{"_id": settingsID, "revision": expectedRevision}, bson.M{"$set": next})
	if err != nil {
		return fmt.Errorf("update archive settings: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	if result.MatchedCount == 0 {
		return ErrRevisionConflict
	}
	return nil
}

// CreateRun inserts a new active run.
//
// Errors: ErrRunActive while another run holds the lock, ErrSlotTaken for a scheduled slot that already ran.
func (r *Repository) CreateRun(ctx context.Context, run Run) error {
	_, err := r.runs.InsertOne(ctx, run)
	if mongo.IsDuplicateKeyError(err) {
		if strings.Contains(err.Error(), "one_per_slot") {
			return ErrSlotTaken
		}
		return ErrRunActive
	}
	if err != nil {
		return fmt.Errorf("insert archive run: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	return nil
}

// SaveRun replaces a run; a finished run gives up the active lock.
func (r *Repository) SaveRun(ctx context.Context, run Run) error {
	if !run.Active() {
		run.Lock = ""
	}
	if _, err := r.runs.ReplaceOne(ctx, bson.M{"_id": run.ID}, run); err != nil {
		return fmt.Errorf("save archive run: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	return nil
}

// RequestCancel flags an active run for cancellation and returns it.
//
// Errors: ErrRunNotFound when the run does not exist; a finished run is returned unchanged.
func (r *Repository) RequestCancel(ctx context.Context, id string, now time.Time) (Run, error) {
	var run Run
	err := r.runs.FindOneAndUpdate(ctx, bson.M{"_id": id, "status": bson.M{"$in": bson.A{StatusQueued, StatusRunning}}},
		bson.M{"$set": bson.M{"cancel_requested": true, "updated_at": now}}, options.FindOneAndUpdate().SetReturnDocument(options.After)).Decode(&run)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return r.GetRun(ctx, id)
	}
	if err != nil {
		return Run{}, fmt.Errorf("request archive run cancel: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	return run, nil
}

// GetRun returns one run.
//
// Errors: ErrRunNotFound.
func (r *Repository) GetRun(ctx context.Context, id string) (Run, error) {
	var run Run
	err := r.runs.FindOne(ctx, bson.M{"_id": id}).Decode(&run)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return Run{}, ErrRunNotFound
	}
	if err != nil {
		return Run{}, fmt.Errorf("read archive run: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	return run, nil
}

// ListRuns returns the newest runs first.
func (r *Repository) ListRuns(ctx context.Context, limit int64) ([]Run, error) {
	return r.findRuns(ctx, bson.M{}, options.Find().SetSort(bson.D{{Key: "created_at", Value: -1}}).SetLimit(limit))
}

// ListActive returns the runs that may still change, oldest first.
func (r *Repository) ListActive(ctx context.Context) ([]Run, error) {
	return r.findRuns(ctx, bson.M{"status": bson.M{"$in": bson.A{StatusQueued, StatusRunning}}}, options.Find().SetSort(bson.D{{Key: "created_at", Value: 1}}))
}

// findRuns decodes the runs matching filter.
func (r *Repository) findRuns(ctx context.Context, filter bson.M, opts *options.FindOptionsBuilder) ([]Run, error) {
	cursor, err := r.runs.Find(ctx, filter, opts)
	if err != nil {
		return nil, fmt.Errorf("find archive runs: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	runs := []Run{}
	if err := cursor.All(ctx, &runs); err != nil {
		return nil, fmt.Errorf("decode archive runs: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	return runs, nil
}

// StorageSince returns the storage measurements taken at or after since, oldest first.
func (r *Repository) StorageSince(ctx context.Context, since time.Time) ([]archivewire.StorageStats, error) {
	cursor, err := r.stats.Find(ctx, bson.M{"at": bson.M{"$gte": since}}, options.Find().SetSort(bson.D{{Key: "at", Value: 1}}))
	if err != nil {
		return nil, fmt.Errorf("find storage stats: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	items := []archivewire.StorageStats{}
	if err := cursor.All(ctx, &items); err != nil {
		return nil, fmt.Errorf("decode storage stats: %w", errors.Join(ErrDatabaseUnavailable, err))
	}
	return items, nil
}
