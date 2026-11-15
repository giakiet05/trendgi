package pipelinemongo

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"github.com/google/uuid"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// newRunRepository returns a repository on an isolated, indexed database.
func newRunRepository(t *testing.T) *RunRepository {
	t.Helper()
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatalf("connect: %v", err)
	}
	database := client.Database(fmt.Sprintf("pipeline_runs_test_%d", time.Now().UnixNano()))
	t.Cleanup(func() {
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		if err := database.Drop(ctx); err != nil {
			t.Errorf("drop database: %v", err)
		}
		if err := client.Disconnect(ctx); err != nil {
			t.Errorf("disconnect: %v", err)
		}
	})
	if err := EnsureRunIndexes(context.Background(), database); err != nil {
		t.Fatalf("indexes: %v", err)
	}
	repository, err := NewRunRepository(database)
	if err != nil {
		t.Fatalf("repository: %v", err)
	}
	return repository
}

func newID() string { return uuid.Must(uuid.NewV7()).String() }

func TestRunRepositoryCreateLockAndReplay(t *testing.T) {
	repository := newRunRepository(t)
	ctx := context.Background()
	now := time.Date(2026, 11, 12, 8, 0, 0, 0, time.UTC)
	first := model.NewRun(newID(), newID(), model.KindIngest, nil, nil, nil, now)
	stored, created, err := repository.Create(ctx, first)
	if err != nil || !created || stored.Lock != model.LockValue {
		t.Fatalf("create: %+v %v %v", stored, created, err)
	}
	replayed, created, err := repository.Create(ctx, model.NewRun(newID(), first.CommandID, model.KindIngest, nil, nil, nil, now))
	if err != nil || created || replayed.ID != first.ID {
		t.Fatalf("replay: %+v %v %v", replayed, created, err)
	}
	if _, _, err := repository.Create(ctx, model.NewRun(newID(), newID(), model.KindIngest, nil, nil, nil, now)); !errors.Is(err, model.ErrRunAlreadyActive) {
		t.Fatalf("second active run err = %v", err)
	}

	// The job input survives a round trip as raw JSON.
	run, _ := repository.FindByID(ctx, first.ID)
	run.Steps[0].Attempts = []model.Attempt{{Number: 1, JobID: newID(), Status: model.StepQueued, Input: json.RawMessage(`{"kind":"INGEST","previous_offsets":[]}`), DispatchedAt: now}}
	saved, err := repository.Save(ctx, run)
	if err != nil || saved.Revision != run.Revision+1 {
		t.Fatalf("save: %+v %v", saved, err)
	}
	if _, err := repository.Save(ctx, run); !errors.Is(err, model.ErrControlConflict) {
		t.Fatalf("stale save err = %v", err)
	}
	reloaded, _ := repository.FindByID(ctx, first.ID)
	if string(reloaded.Steps[0].Attempts[0].Input) != `{"kind":"INGEST","previous_offsets":[]}` {
		t.Fatalf("input round trip = %s", reloaded.Steps[0].Attempts[0].Input)
	}
	if active, err := repository.ListActive(ctx); err != nil || len(active) != 1 {
		t.Fatalf("list active = %v %v", active, err)
	}
}

func TestRunRepositoryControlRetryAndHistory(t *testing.T) {
	repository := newRunRepository(t)
	ctx := context.Background()
	now := time.Date(2026, 11, 12, 8, 0, 0, 0, time.UTC)
	run, _, err := repository.Create(ctx, model.NewRun(newID(), newID(), model.KindIngest, nil, nil, nil, now))
	if err != nil {
		t.Fatalf("create: %v", err)
	}
	paused, err := repository.RequestControl(ctx, run.ID, 0, model.ActionPause, now)
	if err != nil || paused.Status != model.RunPauseRequested || paused.ControlRevision != 1 {
		t.Fatalf("pause: %+v %v", paused, err)
	}
	if replay, err := repository.RequestControl(ctx, run.ID, 0, model.ActionPause, now); err != nil || replay.Revision != paused.Revision {
		t.Fatalf("replayed pause: %+v %v", replay, err)
	}
	if _, err := repository.RequestControl(ctx, run.ID, 0, model.ActionCancel, now); !errors.Is(err, model.ErrControlConflict) {
		t.Fatalf("stale revision err = %v", err)
	}
	if _, err := repository.RequestControl(ctx, run.ID, 1, model.ActionResume, now); !errors.Is(err, model.ErrControlConflict) {
		t.Fatalf("resume before paused err = %v", err)
	}

	// Finish this run as FAILED, start another, and check retry respects the lock.
	failed, _ := repository.FindByID(ctx, run.ID)
	finished := now.Add(time.Minute)
	failed.Status, failed.FinishedAt, failed.Error = model.RunFailed, &finished, &model.RunError{Code: "STEP_FAILED"}
	sealedRun := failed
	sealedRun.Sealed = &model.Sealed{Offsets: []model.Offset{{Topic: "raw-news", EndOffset: 9}}}
	if _, err := repository.Save(ctx, sealedRun); err != nil {
		t.Fatalf("save failed: %v", err)
	}
	other, _, err := repository.Create(ctx, model.NewRun(newID(), newID(), model.KindReprocess, &model.Criteria{LastSeenFrom: now, LastSeenUntil: finished}, nil, nil, now.Add(time.Hour)))
	if err != nil {
		t.Fatalf("create other: %v", err)
	}
	if _, err := repository.RequestControl(ctx, run.ID, 1, model.ActionRetry, now); !errors.Is(err, model.ErrRunAlreadyActive) {
		t.Fatalf("retry while another is active err = %v", err)
	}
	if _, err := repository.RequestControl(ctx, other.ID, 0, model.ActionCancel, now); err != nil {
		t.Fatalf("cancel other: %v", err)
	}
	cancelled, _ := repository.FindByID(ctx, other.ID)
	cancelled.Status = model.RunCancelled
	if _, err := repository.Save(ctx, cancelled); err != nil {
		t.Fatalf("finish other: %v", err)
	}
	retried, err := repository.RequestControl(ctx, run.ID, 1, model.ActionRetry, now)
	if err != nil || retried.Status != model.RunQueued || retried.Error != nil || retried.FinishedAt != nil {
		t.Fatalf("retry: %+v %v", retried, err)
	}

	if latest, err := repository.LatestCompletedIngest(ctx); err != nil || latest != nil {
		t.Fatalf("no completed ingest yet: %+v %v", latest, err)
	}
	page, err := repository.List(ctx, model.RunListOptions{Kind: model.KindReprocess, PageNumber: 1, PageSize: 10})
	if err != nil || page.TotalItems != 1 || page.Items[0].ID != other.ID {
		t.Fatalf("list: %+v %v", page, err)
	}
	if latest, err := repository.Latest(ctx); err != nil || latest.ID != other.ID {
		t.Fatalf("latest: %+v %v", latest, err)
	}
	if active, err := repository.Active(ctx); err != nil || active == nil || active.ID != run.ID {
		t.Fatalf("active: %+v %v", active, err)
	}
}

// TestMigrateStepNames renames stored INGEST steps only when no run is unfinished,
// keeps retired DISCOVER_TOPICS history and is idempotent.
func TestMigrateStepNames(t *testing.T) {
	repository := newRunRepository(t)
	ctx := context.Background()
	database := repository.collection.Database()
	now := time.Date(2026, 11, 12, 8, 0, 0, 0, time.UTC)
	legacy := model.NewRun(newID(), newID(), model.KindIngest, nil, nil, &model.ProcessingParameters{}, now)
	legacy.Steps = []model.Step{
		{Name: "SEAL_INPUT", Stage: model.StagePreprocessing, Status: model.StepCompleted, Attempts: []model.Attempt{}},
		{Name: "INGEST", Stage: model.StagePreprocessing, Status: model.StepCompleted, Attempts: []model.Attempt{{Number: 1, JobID: "job-1", Status: model.StepCompleted}}},
		{Name: "BUILD_DOCUMENTS", Stage: model.StagePreprocessing, Status: model.StepCompleted, Attempts: []model.Attempt{}},
		{Name: "DISCOVER_TOPICS", Stage: model.StageProcessing, Status: model.StepCompleted, Attempts: []model.Attempt{}},
	}
	if _, _, err := repository.Create(ctx, legacy); err != nil {
		t.Fatal(err)
	}
	reprocess := model.NewRun(newID(), newID(), model.KindReprocess, nil, nil, nil, now)
	reprocess.Status = model.RunFailed
	if _, err := repository.collection.InsertOne(ctx, reprocess); err != nil {
		t.Fatal(err)
	}

	if _, err := MigrateStepNames(ctx, database); err == nil {
		t.Fatal("migration accepted an unfinished run")
	}
	if stored, _ := repository.FindByID(ctx, legacy.ID); stored.Steps[1].Name != "INGEST" {
		t.Fatal("refused migration must not rename steps")
	}
	legacy.Status = model.RunCompleted
	if _, err := repository.Save(ctx, legacy); err != nil {
		t.Fatal(err)
	}
	if modified, err := MigrateStepNames(ctx, database); err != nil || modified != 1 {
		t.Fatalf("migrate: modified=%d err=%v", modified, err)
	}
	if modified, err := MigrateStepNames(ctx, database); err != nil || modified != 0 {
		t.Fatalf("second migrate: modified=%d err=%v", modified, err)
	}
	stored, err := repository.FindByID(ctx, legacy.ID)
	if err != nil {
		t.Fatal(err)
	}
	names := []model.StepName{}
	for _, step := range stored.Steps {
		names = append(names, step.Name)
	}
	want := []model.StepName{model.StepSealInput, model.StepStoreObservations, model.StepBuildDocuments, "DISCOVER_TOPICS"}
	if fmt.Sprint(names) != fmt.Sprint(want) || len(stored.Steps[1].Attempts) != 1 || stored.Steps[1].Attempts[0].JobID != "job-1" {
		t.Fatalf("migrated steps = %v attempts=%+v", names, stored.Steps[1].Attempts)
	}
	if untouched, _ := repository.FindByID(ctx, reprocess.ID); untouched.Revision != reprocess.Revision || len(untouched.Steps) != 3 {
		t.Fatalf("run without INGEST changed: %+v", untouched)
	}
	if _, err := MigrateStepNames(ctx, nil); err == nil {
		t.Fatal("nil database accepted")
	}
}
