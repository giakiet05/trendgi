package backup

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"sort"
	"sync"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/backupwire"
	"github.com/giakiet05/thesis/apps/server/internal/events"
	"github.com/giakiet05/thesis/apps/server/internal/runlogs"
	"github.com/gin-gonic/gin"
)

// memoryStore is an in-memory Store with the same lock and slot rules as the MongoDB indexes.
type memoryStore struct {
	mu       sync.Mutex
	settings *Settings
	runs     map[string]Run
}

func newMemoryStore() *memoryStore { return &memoryStore{runs: map[string]Run{}} }

func (m *memoryStore) CurrentSettings(_ context.Context, defaults Settings, now time.Time) (Settings, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.settings == nil {
		seed := defaults
		seed.Revision, seed.UpdatedAt = 1, now
		m.settings = &seed
	}
	return *m.settings, nil
}

func (m *memoryStore) UpdateSettings(_ context.Context, expected int64, next Settings) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.settings.Revision != expected {
		return ErrRevisionConflict
	}
	m.settings = &next
	return nil
}

func (m *memoryStore) CreateRun(_ context.Context, run Run) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, existing := range m.runs {
		if run.ScheduledFor != nil && existing.ScheduledFor != nil && existing.ScheduledFor.Equal(*run.ScheduledFor) {
			return ErrSlotTaken
		}
		if existing.Lock != "" {
			return ErrRunActive
		}
	}
	m.runs[run.ID] = run
	return nil
}

func (m *memoryStore) SaveRun(_ context.Context, run Run) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if !run.Active() {
		run.Lock = ""
	}
	m.runs[run.ID] = run
	return nil
}

func (m *memoryStore) RequestCancel(_ context.Context, id string, now time.Time) (Run, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	run, ok := m.runs[id]
	if !ok {
		return Run{}, ErrRunNotFound
	}
	if run.Active() {
		run.CancelRequested, run.UpdatedAt = true, now
		m.runs[id] = run
	}
	return run, nil
}

func (m *memoryStore) GetRun(_ context.Context, id string) (Run, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	run, ok := m.runs[id]
	if !ok {
		return Run{}, ErrRunNotFound
	}
	return run, nil
}

func (m *memoryStore) ListRuns(context.Context, int64) ([]Run, error) {
	return m.all(func(Run) bool { return true }), nil
}

func (m *memoryStore) ListActive(context.Context) ([]Run, error) { return m.all(Run.Active), nil }

func (m *memoryStore) StorageSince(context.Context, time.Time) ([]backupwire.StorageStats, error) {
	return []backupwire.StorageStats{}, nil
}

// all returns matching runs, oldest first.
func (m *memoryStore) all(keep func(Run) bool) []Run {
	m.mu.Lock()
	defer m.mu.Unlock()
	runs := []Run{}
	for _, run := range m.runs {
		if keep(run) {
			runs = append(runs, run)
		}
	}
	sort.Slice(runs, func(i, j int) bool { return runs[i].CreatedAt.Before(runs[j].CreatedAt) })
	return runs
}

// fakeWorker answers like the backup worker API.
type fakeWorker struct {
	jobs      map[string]backupwire.Job
	submitErr error
	getErr    error
	cancelled []string
	submitted int
}

func newFakeWorker() *fakeWorker { return &fakeWorker{jobs: map[string]backupwire.Job{}} }

func (f *fakeWorker) Submit(_ context.Context, command backupwire.Command) (backupwire.Job, error) {
	if f.submitErr != nil {
		return backupwire.Job{}, f.submitErr
	}
	f.submitted++
	if job, ok := f.jobs[command.CommandID]; ok {
		return job, nil
	}
	job := backupwire.Job{ID: command.CommandID, CommandID: command.CommandID, Status: backupwire.StatusRunning}
	for _, step := range command.Steps {
		job.Steps = append(job.Steps, backupwire.StepState{Type: step, Status: backupwire.StatusPending})
	}
	f.jobs[job.ID] = job
	return job, nil
}

func (f *fakeWorker) Get(_ context.Context, id string) (backupwire.Job, error) {
	if f.getErr != nil {
		return backupwire.Job{}, f.getErr
	}
	job, ok := f.jobs[id]
	if !ok {
		return backupwire.Job{}, ErrJobNotFound
	}
	return job, nil
}

func (f *fakeWorker) Cancel(_ context.Context, id string) (backupwire.Job, error) {
	f.cancelled = append(f.cancelled, id)
	return f.jobs[id], nil
}

func (f *fakeWorker) Backups(context.Context) ([]backupwire.Backup, error) {
	return []backupwire.Backup{{Name: "trend_detection-20261126T193000Z.archive.gz"}}, nil
}

// recorder keeps published events.
type recorder struct {
	mu     sync.Mutex
	events []events.Event
}

func (r *recorder) Publish(event events.Event) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.events = append(r.events, event)
}

// clock is a settable time source.
type clock struct{ at time.Time }

func (c *clock) now() time.Time { return c.at }

// newTestService wires a service over in-memory fakes at 2026-11-27 01:00 Asia/Ho_Chi_Minh (18:00 UTC the day before).
func newTestService(t *testing.T) (*Service, *memoryStore, *fakeWorker, *clock, *recorder) {
	t.Helper()
	store, worker, events, now := newMemoryStore(), newFakeWorker(), &recorder{}, &clock{at: time.Date(2026, 11, 26, 18, 0, 0, 0, time.UTC)}
	service, err := NewService(store, worker, nil, events, slog.New(slog.NewTextHandler(io.Discard, nil)),
		Options{Now: now.now, UnavailableTimeout: 10 * time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	return service, store, worker, now, events
}

func TestSettingsValidation(t *testing.T) {
	valid := DefaultSettings()
	if err := valid.Validate(); err != nil {
		t.Fatalf("defaults invalid: %v", err)
	}
	cases := map[string]func(*Settings){
		"daily time": func(s *Settings) { s.DailyTime = "25:00" },
		"timezone":   func(s *Settings) { s.Timezone = "Mars/Base" },
		"no daily":   func(s *Settings) { s.RetentionDaily = 0 },
		"weekly":     func(s *Settings) { s.RetentionWeekly = 53 },
		"hot days":   func(s *Settings) { s.MediaHotDays = 3 },
		"local zone": func(s *Settings) { s.Timezone = "Local" },
	}
	for name, change := range cases {
		settings := DefaultSettings()
		change(&settings)
		var invalid ValidationError
		if err := settings.Validate(); !errors.As(err, &invalid) {
			t.Errorf("%s: err = %v, want ValidationError", name, err)
		}
	}
}

func TestDefaultsArePausedWithCleanupOff(t *testing.T) {
	service, _, _, _, _ := newTestService(t)
	view, err := service.GetSettings(context.Background())
	if err != nil || !view.Paused || view.CleanupEnabled || view.NextRunAt != nil || view.MediaHotDays != 30 {
		t.Fatalf("view = %+v, err = %v", view, err)
	}
}

func TestScheduleFiresOnlySlotsAfterResume(t *testing.T) {
	service, store, _, now, _ := newTestService(t)
	ctx := context.Background()
	service.ScheduleTick(ctx) // paused by default
	if len(store.runs) != 0 {
		t.Fatal("paused schedule created a run")
	}
	// Resume at 01:00 local: yesterday's 02:30 slot passed while paused and must not run.
	view, err := service.SetPaused(ctx, false)
	if err != nil || view.NextRunAt == nil || !view.NextRunAt.Equal(time.Date(2026, 11, 26, 19, 30, 0, 0, time.UTC)) {
		t.Fatalf("resume: %+v %v", view, err)
	}
	service.ScheduleTick(ctx)
	if len(store.runs) != 0 {
		t.Fatal("a slot from before the resume was fired")
	}
	now.at = time.Date(2026, 11, 26, 19, 31, 0, 0, time.UTC) // 02:31 local
	service.ScheduleTick(ctx)
	service.ScheduleTick(ctx)
	runs := store.all(func(Run) bool { return true })
	if len(runs) != 1 || runs[0].Trigger != TriggerSchedule || runs[0].Status != StatusQueued || len(runs[0].Steps) != 4 {
		t.Fatalf("runs = %+v", runs)
	}
	if !runs[0].ScheduledFor.Equal(time.Date(2026, 11, 26, 19, 30, 0, 0, time.UTC)) || runs[0].Settings.CleanupEnabled {
		t.Fatalf("scheduled run = %+v", runs[0])
	}
}

func TestManualRunRejectedWhileActive(t *testing.T) {
	service, _, _, _, events := newTestService(t)
	ctx := context.Background()
	run, err := service.StartRun(ctx, []backupwire.StepType{backupwire.StepBackupMedia, backupwire.StepMeasure})
	if err != nil {
		t.Fatal(err)
	}
	if run.Steps[0] != backupwire.StepMeasure || run.Steps[1] != backupwire.StepBackupMedia {
		t.Fatalf("steps not in canonical order: %v", run.Steps)
	}
	if _, err := service.StartRun(ctx, []backupwire.StepType{backupwire.StepMeasure}); !errors.Is(err, ErrRunActive) {
		t.Fatalf("err = %v, want ErrRunActive", err)
	}
	var invalid ValidationError
	if _, err := service.StartRun(ctx, []backupwire.StepType{backupwire.StepRestoreMongo}); !errors.As(err, &invalid) {
		t.Fatalf("restore step in a manual run: err = %v", err)
	}
	if len(events.events) == 0 || events.events[0].Type != "backup.run" {
		t.Fatalf("events = %+v", events.events)
	}
}

func TestRestoreConfirmation(t *testing.T) {
	service, _, _, _, _ := newTestService(t)
	ctx := context.Background()
	backup := "trend_detection-20261126T193000Z.archive.gz"
	if _, err := service.StartRestore(ctx, RestoreRequest{Backup: backup}); !errors.Is(err, ErrConfirmation) {
		t.Fatalf("missing confirm: err = %v", err)
	}
	if _, err := service.StartRestore(ctx, RestoreRequest{Backup: backup, Confirm: "restore"}); !errors.Is(err, ErrConfirmation) {
		t.Fatalf("lowercase confirm: err = %v", err)
	}
	var invalid ValidationError
	if _, err := service.StartRestore(ctx, RestoreRequest{Backup: "../etc/passwd", Confirm: RestoreConfirmation}); !errors.As(err, &invalid) {
		t.Fatalf("bad name: err = %v", err)
	}
	if _, err := service.StartRestore(ctx, RestoreRequest{Confirm: RestoreConfirmation}); !errors.As(err, &invalid) {
		t.Fatalf("empty selection: err = %v", err)
	}
	from := time.Date(2026, 11, 1, 0, 0, 0, 0, time.UTC)
	run, err := service.StartRestore(ctx, RestoreRequest{Backup: backup, Media: true, From: &from, Confirm: RestoreConfirmation})
	if err != nil || run.Trigger != TriggerRestore || len(run.Steps) != 2 || run.Restore.Backup != backup {
		t.Fatalf("run = %+v, err = %v", run, err)
	}
}

func TestTrackerLifecycle(t *testing.T) {
	service, store, worker, now, _ := newTestService(t)
	ctx := context.Background()
	run, _ := service.StartRun(ctx, []backupwire.StepType{backupwire.StepMeasure})
	service.TrackTick(ctx)
	current, _ := store.GetRun(ctx, run.ID)
	if current.Status != StatusRunning || current.StartedAt == nil || worker.submitted != 1 {
		t.Fatalf("after submit: %+v", current)
	}
	finished := now.at.Add(time.Minute)
	job := worker.jobs[run.ID]
	job.Status, job.FinishedAt = backupwire.StatusSucceeded, &finished
	job.Steps[0].Status = backupwire.StatusSucceeded
	worker.jobs[run.ID] = job
	service.TrackTick(ctx)
	current, _ = store.GetRun(ctx, run.ID)
	if current.Status != StatusSucceeded || current.Lock != "" || !current.FinishedAt.Equal(finished) {
		t.Fatalf("after finish: %+v", current)
	}
	// The lock is free again: a new run can start.
	if _, err := service.StartRun(ctx, []backupwire.StepType{backupwire.StepMeasure}); err != nil {
		t.Fatalf("second run: %v", err)
	}
}

func TestTrackerFailsRunLostByWorkerRestart(t *testing.T) {
	service, store, worker, _, _ := newTestService(t)
	ctx := context.Background()
	run, _ := service.StartRun(ctx, []backupwire.StepType{backupwire.StepMeasure, backupwire.StepBackupMongo})
	service.TrackTick(ctx)
	job := worker.jobs[run.ID]
	job.Steps[0].Status = backupwire.StatusRunning
	worker.jobs[run.ID] = job
	service.TrackTick(ctx)
	delete(worker.jobs, run.ID) // backup worker restarted
	service.TrackTick(ctx)
	current, _ := store.GetRun(ctx, run.ID)
	if current.Status != StatusFailed || current.Error == nil || current.Error.Code != ErrorWorkerLost {
		t.Fatalf("run = %+v", current)
	}
	if current.StepStates[0].Status != backupwire.StatusFailed || current.StepStates[1].Status != backupwire.StatusCancelled {
		t.Fatalf("steps = %+v", current.StepStates)
	}
	if worker.submitted != 1 {
		t.Fatalf("a lost job was resubmitted (%d submissions)", worker.submitted)
	}
}

func TestTrackerToleratesBriefOutageThenFails(t *testing.T) {
	service, store, worker, now, _ := newTestService(t)
	ctx := context.Background()
	run, _ := service.StartRun(ctx, []backupwire.StepType{backupwire.StepMeasure})
	worker.submitErr = ErrWorkerUnavailable
	service.TrackTick(ctx)
	if current, _ := store.GetRun(ctx, run.ID); current.Status != StatusQueued {
		t.Fatalf("failed during a brief outage: %+v", current)
	}
	now.at = now.at.Add(11 * time.Minute)
	service.TrackTick(ctx)
	if current, _ := store.GetRun(ctx, run.ID); current.Status != StatusFailed || current.Error.Code != ErrorBackupUnavailable {
		t.Fatalf("run = %+v", current)
	}
}

func TestCancelQueuedAndRunning(t *testing.T) {
	service, store, worker, _, _ := newTestService(t)
	ctx := context.Background()
	queued, _ := service.StartRun(ctx, []backupwire.StepType{backupwire.StepMeasure})
	if _, err := service.Cancel(ctx, queued.ID); err != nil {
		t.Fatal(err)
	}
	service.TrackTick(ctx)
	if current, _ := store.GetRun(ctx, queued.ID); current.Status != StatusCancelled || worker.submitted != 0 {
		t.Fatalf("queued cancel: %+v", current)
	}
	running, _ := service.StartRun(ctx, []backupwire.StepType{backupwire.StepMeasure})
	service.TrackTick(ctx)
	if _, err := service.Cancel(ctx, running.ID); err != nil {
		t.Fatal(err)
	}
	service.TrackTick(ctx)
	service.TrackTick(ctx)
	if len(worker.cancelled) != 1 || worker.cancelled[0] != running.ID {
		t.Fatalf("cancel delivered %v times", worker.cancelled)
	}
	if _, err := service.Cancel(ctx, "missing"); !errors.Is(err, ErrRunNotFound) {
		t.Fatalf("missing run: err = %v", err)
	}
}

func TestUpdateSettingsKeepsPausedAndChecksRevision(t *testing.T) {
	service, _, _, _, events := newTestService(t)
	ctx := context.Background()
	next := DefaultSettings()
	next.Paused, next.CleanupEnabled, next.MediaHotDays = false, true, 45
	view, err := service.UpdateSettings(ctx, 1, next)
	if err != nil || !view.Paused || !view.CleanupEnabled || view.MediaHotDays != 45 || view.Revision != 2 {
		t.Fatalf("view = %+v, err = %v", view, err)
	}
	if _, err := service.UpdateSettings(ctx, 1, next); !errors.Is(err, ErrRevisionConflict) {
		t.Fatalf("stale revision: err = %v", err)
	}
	if last := events.events[len(events.events)-1]; last.Type != "backup.settings" {
		t.Fatalf("event = %+v", last)
	}
}

func TestHandler(t *testing.T) {
	gin.SetMode(gin.TestMode)
	service, _, _, _, _ := newTestService(t)
	logger := slog.New(slog.NewTextHandler(io.Discard, nil))
	logs, _ := runlogs.NewHandler(stubLogs{}, logger)
	drive, err := NewDriveService(&fakeDriveWorker{}, nil, "", "", "")
	if err != nil {
		t.Fatal(err)
	}
	handler, err := NewHandler(service, drive, logs, logger)
	if err != nil {
		t.Fatal(err)
	}
	router := gin.New()
	if err := RegisterRoutes(router.Group("/api/v1/admin/backup"), handler); err != nil {
		t.Fatal(err)
	}
	call := func(method, path string, body any) (int, map[string]any) {
		var reader io.Reader
		if body != nil {
			data, _ := json.Marshal(body)
			reader = bytes.NewReader(data)
		}
		request := httptest.NewRequest(method, path, reader)
		if body != nil {
			request.Header.Set("Content-Type", "application/json")
		}
		recorder := httptest.NewRecorder()
		router.ServeHTTP(recorder, request)
		var decoded map[string]any
		_ = json.Unmarshal(recorder.Body.Bytes(), &decoded)
		return recorder.Code, decoded
	}
	if code, body := call(http.MethodPost, "/api/v1/admin/backup/restore", map[string]any{"backup": "trend_detection-20261126T193000Z.archive.gz"}); code != http.StatusUnprocessableEntity ||
		body["error"].(map[string]any)["code"] != "CONFIRMATION_REQUIRED" {
		t.Fatalf("restore without confirm: %d %v", code, body)
	}
	if code, _ := call(http.MethodPost, "/api/v1/admin/backup/runs", map[string]any{"steps": []string{"MEASURE"}}); code != http.StatusAccepted {
		t.Fatalf("run now: %d", code)
	}
	if code, body := call(http.MethodPost, "/api/v1/admin/backup/runs", map[string]any{"steps": []string{"MEASURE"}}); code != http.StatusConflict ||
		body["error"].(map[string]any)["code"] != "BACKUP_RUN_ACTIVE" {
		t.Fatalf("second run: %d %v", code, body)
	}
	if code, _ := call(http.MethodGet, "/api/v1/admin/backup/runs/missing", nil); code != http.StatusNotFound {
		t.Fatalf("missing run: %d", code)
	}
	if code, _ := call(http.MethodGet, "/api/v1/admin/backup/runs?limit=0", nil); code != http.StatusBadRequest {
		t.Fatalf("bad limit: %d", code)
	}
	if code, _ := call(http.MethodPost, "/api/v1/admin/backup/schedule/resume", nil); code != http.StatusOK {
		t.Fatalf("resume: %d", code)
	}
	if code, body := call(http.MethodGet, "/api/v1/admin/backup/settings", nil); code != http.StatusOK || body["data"].(map[string]any)["paused"] != false {
		t.Fatalf("settings: %d %v", code, body)
	}
	if code, _ := call(http.MethodGet, "/api/v1/admin/backup/backups", nil); code != http.StatusOK {
		t.Fatalf("backups: %d", code)
	}
	if code, _ := call(http.MethodGet, "/api/v1/admin/backup/runs/x/logs", nil); code != http.StatusOK {
		t.Fatalf("logs: %d", code)
	}
}

// stubLogs returns an empty log page.
type stubLogs struct{}

func (stubLogs) List(context.Context, runlogs.Query) (runlogs.Page, error) {
	return runlogs.Page{Items: []runlogs.Entry{}}, nil
}
