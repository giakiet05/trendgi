package service

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"github.com/google/uuid"
)

// memoryStore mirrors the Mongo repository: CAS on revision, one active run, control rules.
type memoryStore struct{ runs map[string]model.PipelineRun }

func (m *memoryStore) Create(_ context.Context, run model.PipelineRun) (model.PipelineRun, bool, error) {
	for _, existing := range m.runs {
		if existing.CommandID == run.CommandID {
			return existing, false, nil
		}
		if existing.Status.IsActive() {
			return model.PipelineRun{}, false, model.ErrRunAlreadyActive
		}
	}
	m.runs[run.ID] = cloneRun(run)
	return run, true, nil
}
func (m *memoryStore) FindScheduled(_ context.Context, kind model.Kind, slot time.Time) (*model.PipelineRun, error) {
	for _, run := range m.runs {
		if run.Kind == kind && run.ScheduledFor != nil && run.ScheduledFor.Equal(slot) {
			copied := cloneRun(run)
			return &copied, nil
		}
	}
	return nil, nil
}
func (m *memoryStore) FindByID(_ context.Context, id string) (model.PipelineRun, error) {
	run, ok := m.runs[id]
	if !ok {
		return run, model.ErrRunNotFound
	}
	return cloneRun(run), nil
}
func (m *memoryStore) List(context.Context, model.RunListOptions) (model.Page[model.PipelineRun], error) {
	return model.Page[model.PipelineRun]{}, nil
}
func (m *memoryStore) ListActive(context.Context) ([]model.PipelineRun, error) {
	var active []model.PipelineRun
	for _, run := range m.runs {
		if run.Status.IsActive() {
			active = append(active, cloneRun(run))
		}
	}
	return active, nil
}
func (m *memoryStore) WorkedTimes(_ context.Context, ids []string) (map[string]model.Worked, error) {
	times := map[string]model.Worked{}
	for _, id := range ids {
		if run, found := m.runs[id]; found {
			times[id] = model.WorkedTime(run.Steps)
		}
	}
	return times, nil
}
func (m *memoryStore) Latest(context.Context) (*model.PipelineRun, error) { return nil, nil }
func (m *memoryStore) Active(context.Context) (*model.PipelineRun, error) {
	for _, run := range m.runs {
		if run.Status.IsActive() {
			copied := cloneRun(run)
			return &copied, nil
		}
	}
	return nil, nil
}
func (m *memoryStore) LatestCompletedIngest(context.Context) (*model.PipelineRun, error) {
	var latest *model.PipelineRun
	for _, run := range m.runs {
		if run.Kind == model.KindIngest && run.Status == model.RunCompleted && (latest == nil || run.FinishedAt.After(*latest.FinishedAt)) {
			copy := cloneRun(run)
			latest = &copy
		}
	}
	return latest, nil
}
func (m *memoryStore) LatestEvaluatedAt(_ context.Context, namespace string, since *time.Time) (*time.Time, error) {
	var latest *time.Time
	for _, run := range m.runs {
		if run.Status != model.RunCompleted || run.Sealed == nil || run.Sealed.EvaluatedAt == nil {
			continue
		}
		if since != nil && (run.FinishedAt == nil || !run.FinishedAt.After(*since)) {
			continue
		}
		if run.Parameters == nil || run.Parameters.TopicNamespace != namespace {
			if namespace != "" || run.Parameters != nil && run.Parameters.TopicNamespace != "" {
				continue
			}
		}
		if slices.ContainsFunc(run.Steps, func(step model.Step) bool { return step.Name == model.StepUpdateTrends }) &&
			(latest == nil || run.Sealed.EvaluatedAt.After(*latest)) {
			value := *run.Sealed.EvaluatedAt
			latest = &value
		}
	}
	return latest, nil
}
func (m *memoryStore) Save(_ context.Context, run model.PipelineRun) (model.PipelineRun, error) {
	if m.runs[run.ID].Revision != run.Revision {
		return run, model.ErrControlConflict
	}
	run.Revision++
	m.runs[run.ID] = cloneRun(run)
	return run, nil
}
func (m *memoryStore) RequestControl(ctx context.Context, id string, expected int64, action string, now time.Time) (model.PipelineRun, error) {
	run, err := m.FindByID(ctx, id)
	if err != nil {
		return run, err
	}
	if run.ControlRevision == expected+1 && run.ControlAction == action {
		return run, nil
	}
	if run.ControlRevision != expected {
		return run, model.ErrControlConflict
	}
	status, err := model.ControlTransition(run.Status, action)
	if err != nil {
		return run, err
	}
	run.Status, run.ControlRevision, run.ControlAction, run.ControlRequestedAt = status, expected+1, action, &now
	if action == model.ActionRetry {
		run.Error, run.FinishedAt = nil, nil
	}
	return m.Save(ctx, run)
}

// fakeWorker keeps jobs in memory; tests move them between states.
type fakeWorker struct {
	jobs      map[string]model.JobSnapshot
	commands  []model.JobCommand
	cancels   []int64
	submitErr error
	getErr    error
	lostJobs  map[string]bool
	marks     []model.Watermark
	marksErr  error
	offsets   []model.PartitionOffset
	queries   []string
	// models are the worker's language models; nil means it runs without the LLM.
	models    *model.LanguageModels
	modelsErr error
}

// lunaModels is what a worker with the production settings reports.
var lunaModels = model.LanguageModels{DecisionProvider: "openai", DecisionModel: "gpt-6-luna", ResponseProvider: "openai", ResponseModel: "gpt-6-luna"}

func (w *fakeWorker) Models(context.Context) (*model.LanguageModels, error) {
	return w.models, w.modelsErr
}

func (w *fakeWorker) Watermarks(context.Context) ([]model.Watermark, error) {
	return w.marks, w.marksErr
}

func (w *fakeWorker) OffsetsAt(_ context.Context, target string) ([]model.PartitionOffset, error) {
	w.queries = append(w.queries, target)
	return w.offsets, nil
}

func newWorker() *fakeWorker {
	models := lunaModels
	return &fakeWorker{jobs: map[string]model.JobSnapshot{}, lostJobs: map[string]bool{}, models: &models}
}

func (w *fakeWorker) Submit(_ context.Context, command model.JobCommand) (model.JobSnapshot, error) {
	if w.submitErr != nil {
		return model.JobSnapshot{}, w.submitErr
	}
	if snapshot, ok := w.jobs[command.JobID]; ok {
		return snapshot, nil
	}
	w.commands = append(w.commands, command)
	snapshot := model.JobSnapshot{JobID: command.JobID, RunID: command.RunID, Step: command.Step, AttemptNumber: command.AttemptNumber,
		State: model.JobQueued, AcceptedAt: time.Now().UTC(), SnapshotRevision: 1}
	w.jobs[command.JobID] = snapshot
	return snapshot, nil
}
func (w *fakeWorker) Get(_ context.Context, jobID string) (model.JobSnapshot, error) {
	if w.getErr != nil {
		return model.JobSnapshot{}, w.getErr
	}
	if w.lostJobs[jobID] {
		return model.JobSnapshot{}, model.ErrJobNotFound
	}
	snapshot, ok := w.jobs[jobID]
	if !ok {
		return snapshot, model.ErrJobNotFound
	}
	return snapshot, nil
}
func (w *fakeWorker) Cancel(_ context.Context, jobID string, revision int64) (model.JobSnapshot, error) {
	snapshot, ok := w.jobs[jobID]
	if !ok {
		return snapshot, model.ErrJobNotFound
	}
	w.cancels = append(w.cancels, revision)
	if snapshot.State == model.JobCompleted || snapshot.State == model.JobFailed || snapshot.State == model.JobCancelled {
		return snapshot, model.ErrControlConflict
	}
	return w.set(jobID, model.JobCancelRequested, nil, nil), nil
}

// set moves a job to a new state with an increased snapshot revision.
func (w *fakeWorker) set(jobID string, state model.JobState, result *model.JobResult, failure *model.RunError) model.JobSnapshot {
	snapshot := w.jobs[jobID]
	snapshot.State, snapshot.Result, snapshot.Error = state, result, failure
	snapshot.SnapshotRevision++
	w.jobs[jobID] = snapshot
	return snapshot
}

// last returns the newest submitted command.
func (w *fakeWorker) last() model.JobCommand { return w.commands[len(w.commands)-1] }

// complete finishes the newest job; SEAL_INPUT returns offsets and the evaluation time.
func (w *fakeWorker) complete(offsets []model.Offset) {
	result := &model.JobResult{Counts: map[string]int64{"records_read": 3}, PreprocessingVersion: "v1"}
	if w.last().Step == model.StepSealInput {
		result.Output.Offsets = offsets
		var input model.JobInput
		_ = json.Unmarshal(w.last().Input, &input)
		evaluated := "2026-11-12T08:00:00Z"
		if input.EvaluatedAt != nil {
			evaluated = *input.EvaluatedAt
		}
		result.Output.EvaluatedAt = &evaluated
	}
	w.set(w.last().JobID, model.JobCompleted, result, nil)
}

type harness struct {
	t       *testing.T
	store   *memoryStore
	worker  *fakeWorker
	service *Service
	now     time.Time
}

func newHarness(t *testing.T) *harness { return newHarnessWith(t, nil) }

// newHarnessWith enables the Processing stage when parameters are given.
func newHarnessWith(t *testing.T, processing *model.ProcessingParameters) *harness {
	t.Helper()
	h := &harness{t: t, store: &memoryStore{runs: map[string]model.PipelineRun{}}, worker: newWorker(), now: time.Date(2026, 11, 12, 8, 0, 0, 0, time.UTC)}
	if _, err := New(h.store, nil, h.worker, slog.New(slog.NewTextHandler(io.Discard, nil)), Options{PollInterval: time.Second, UnavailableTimeout: time.Minute}); err == nil {
		t.Fatal("expected nil document reader to be rejected")
	}
	service, err := New(h.store, noDocuments{}, h.worker, slog.New(slog.NewTextHandler(io.Discard, nil)), Options{PollInterval: time.Second, UnavailableTimeout: time.Minute, Processing: processing})
	if err != nil {
		t.Fatalf("new service: %v", err)
	}
	service.now = func() time.Time { return h.now }
	h.service = service
	return h
}

type noDocuments struct{}

func (noDocuments) Summary(context.Context) (model.Summary, error) { return model.Summary{}, nil }
func (noDocuments) ListDocuments(context.Context, model.DocumentListOptions) (model.Page[model.ItemDocument], error) {
	return model.Page[model.ItemDocument]{}, nil
}
func (noDocuments) GetDocument(context.Context, string) (model.DocumentDetail, error) {
	return model.DocumentDetail{}, model.ErrDocumentNotFound
}

func key() string { return uuid.Must(uuid.NewV7()).String() }

// tick runs one tracker pass over a run and returns its stored state.
func (h *harness) tick(id string) model.PipelineRun {
	h.t.Helper()
	run, err := h.store.FindByID(context.Background(), id)
	if err != nil {
		h.t.Fatalf("find: %v", err)
	}
	if run.Status.IsActive() {
		if _, err := h.service.advance(context.Background(), run); err != nil {
			h.t.Fatalf("advance: %v", err)
		}
	}
	stored, _ := h.store.FindByID(context.Background(), id)
	return stored
}

func (h *harness) create(kind model.Kind, criteria *model.Criteria) model.PipelineRun {
	h.t.Helper()
	run, created, err := h.service.CreateRun(context.Background(), key(), kind, criteria, nil)
	if err != nil || !created {
		h.t.Fatalf("create: %v %v", created, err)
	}
	return run
}

func (h *harness) control(id, action string) model.PipelineRun {
	h.t.Helper()
	run, _ := h.store.FindByID(context.Background(), id)
	updated, err := h.service.Control(context.Background(), id, action, run.ControlRevision)
	if err != nil {
		h.t.Fatalf("%s: %v", action, err)
	}
	return updated
}

func stepStatuses(run model.PipelineRun) []model.StepStatus {
	statuses := []model.StepStatus{}
	for _, step := range run.Steps {
		statuses = append(statuses, step.Status)
	}
	return statuses
}

var sealedOffsets = []model.Offset{{Topic: "raw-news", Partition: 0, StartOffset: 0, EndOffset: 3}}

func TestIngestRunsAllStepsAndNextRunContinuesOffsets(t *testing.T) {
	h := newHarness(t)
	run := h.create(model.KindIngest, nil)
	if run.Status != model.RunRunning || run.Steps[0].Status != model.StepQueued || run.Steps[0].Attempts[0].AcceptedAt == nil {
		t.Fatalf("after create: %+v", run)
	}
	var seal model.JobInput
	if err := json.Unmarshal(h.worker.last().Input, &seal); err != nil || seal.PreviousOffsets == nil || len(seal.PreviousOffsets) != 0 {
		t.Fatalf("first seal input = %s (%v)", h.worker.last().Input, err)
	}
	h.worker.complete(sealedOffsets)
	run = h.tick(run.ID)
	if run.Sealed == nil || len(run.Sealed.Offsets) != 1 || run.PreprocessingVersion != "v1" || h.worker.last().Step != model.StepStoreObservations {
		t.Fatalf("after seal: %+v", run)
	}
	var ingest model.JobInput
	if err := json.Unmarshal(h.worker.last().Input, &ingest); err != nil || !slices.Equal(ingest.Offsets, sealedOffsets) {
		t.Fatalf("ingest input = %s", h.worker.last().Input)
	}
	h.worker.complete(nil)
	h.tick(run.ID)
	h.worker.complete(nil)
	h.tick(run.ID)
	h.worker.complete(nil)
	run = h.tick(run.ID)
	if run.Status != model.RunCompleted || !slices.Equal(stepStatuses(run), []model.StepStatus{model.StepCompleted, model.StepCompleted, model.StepCompleted, model.StepCompleted}) || run.FinishedAt == nil {
		t.Fatalf("final: %+v", run)
	}
	if run.Steps[1].Attempts[0].Counts["records_read"] != 3 {
		t.Fatalf("counts not stored: %+v", run.Steps[1].Attempts[0])
	}

	h.now = h.now.Add(time.Hour)
	next := h.create(model.KindIngest, nil)
	var nextSeal model.JobInput
	if err := json.Unmarshal(h.worker.last().Input, &nextSeal); err != nil || !slices.Equal(nextSeal.PreviousOffsets, sealedOffsets) {
		t.Fatalf("next seal input = %s", h.worker.last().Input)
	}
	if next.ID == run.ID {
		t.Fatal("expected a new run")
	}
}

func TestPauseAtStepBoundaryThenResume(t *testing.T) {
	h := newHarness(t)
	run := h.create(model.KindIngest, nil)
	h.worker.complete(sealedOffsets)
	h.tick(run.ID) // INGEST dispatched
	paused := h.control(run.ID, model.ActionPause)
	if paused.Status != model.RunPauseRequested {
		t.Fatalf("pause requested: %s", paused.Status)
	}
	submitted := len(h.worker.commands)
	h.worker.complete(nil)
	run = h.tick(run.ID)
	if run.Status != model.RunPaused || len(h.worker.commands) != submitted || run.Steps[2].Status != model.StepPending {
		t.Fatalf("paused: %s commands=%d steps=%v", run.Status, len(h.worker.commands), stepStatuses(run))
	}
	run = h.tick(run.ID)
	if run.Status != model.RunPaused || len(h.worker.commands) != submitted {
		t.Fatal("a paused run must not dispatch")
	}
	resumed := h.control(run.ID, model.ActionResume)
	if resumed.Status != model.RunRunning || h.worker.last().Step != model.StepExtractOcr {
		t.Fatalf("resume: %s last=%s", resumed.Status, h.worker.last().Step)
	}
}

func TestCancelRunningJobAndPausedRun(t *testing.T) {
	h := newHarness(t)
	run := h.create(model.KindIngest, nil)
	h.worker.set(h.worker.last().JobID, model.JobRunning, nil, nil)
	cancelled := h.control(run.ID, model.ActionCancel)
	if cancelled.Status != model.RunCancelRequested || !slices.Equal(h.worker.cancels, []int64{1}) || cancelled.Steps[0].Status != model.StepCancelRequested {
		t.Fatalf("cancel requested: %+v cancels=%v", cancelled.Status, h.worker.cancels)
	}
	run = h.tick(run.ID)
	if len(h.worker.cancels) != 1 {
		t.Fatalf("cancel must be sent once per revision: %v", h.worker.cancels)
	}
	h.worker.set(h.worker.last().JobID, model.JobCancelled, nil, nil)
	run = h.tick(run.ID)
	if run.Status != model.RunCancelled || run.Steps[0].Status != model.StepCancelled {
		t.Fatalf("cancelled: %s %v", run.Status, stepStatuses(run))
	}
	if _, err := h.service.Control(context.Background(), run.ID, model.ActionRetry, run.ControlRevision); !errors.Is(err, model.ErrControlConflict) {
		t.Fatalf("cancelled runs are final: %v", err)
	}

	second := h.create(model.KindIngest, nil)
	h.worker.complete(sealedOffsets)
	h.control(second.ID, model.ActionPause)
	h.worker.complete(nil) // the dispatched INGEST finishes
	second = h.tick(second.ID)
	if second.Status != model.RunPaused {
		t.Fatalf("expected paused, got %s", second.Status)
	}
	second = h.control(second.ID, model.ActionCancel)
	if second.Status != model.RunCancelled || second.Steps[2].Status != model.StepPending {
		t.Fatalf("cancel while paused: %s %v", second.Status, stepStatuses(second))
	}
}

func TestFailureThenRetryReusesSealedInput(t *testing.T) {
	h := newHarness(t)
	run := h.create(model.KindIngest, nil)
	h.worker.complete(sealedOffsets)
	h.tick(run.ID)
	failedJob := h.worker.last()
	h.worker.set(failedJob.JobID, model.JobFailed, nil, &model.RunError{Code: "STEP_FAILED", Message: "SparkException: boom"})
	run = h.tick(run.ID)
	if run.Status != model.RunFailed || run.Error == nil || run.Error.Code != "STEP_FAILED" || run.Steps[1].Status != model.StepFailed {
		t.Fatalf("failed: %+v", run)
	}
	retried := h.control(run.ID, model.ActionRetry)
	retryJob := h.worker.last()
	if retried.Status != model.RunRunning || retryJob.Step != model.StepStoreObservations || retryJob.AttemptNumber != 2 || retryJob.JobID == failedJob.JobID || string(retryJob.Input) != string(failedJob.Input) {
		t.Fatalf("retry: %s job=%+v", retried.Status, retryJob)
	}
	if retried.Steps[0].Attempts[0].Number != 1 || len(retried.Steps[0].Attempts) != 1 {
		t.Fatal("completed steps must not be re-run")
	}
}

func TestLostJobAutoRetriesOnceThenBecomesUnknownAndRetryable(t *testing.T) {
	h := newHarness(t)
	run := h.create(model.KindIngest, nil)
	firstJobID := h.worker.last().JobID
	h.worker.lostJobs[firstJobID] = true
	run = h.tick(run.ID)
	// First JOB_LOST automatically retries the interrupted step once without failing the run.
	if run.Status != model.RunRunning || run.AutoRetries != 1 || run.AutoRetriedStep != model.StepSealInput {
		t.Fatalf("first lost should auto-retry: %+v", run)
	}
	if len(run.Steps[0].Attempts) != 2 || run.Steps[0].Attempts[0].Status != model.StepUnknown || run.Steps[0].Attempts[1].Status != model.StepQueued {
		t.Fatalf("attempts after auto-retry: %+v", run.Steps[0].Attempts)
	}
	// Second JOB_LOST stops at UNKNOWN with a clear reason and still permits manual retry.
	secondJobID := h.worker.last().JobID
	h.worker.lostJobs[secondJobID] = true
	run = h.tick(run.ID)
	if run.Status != model.RunUnknown || run.Steps[0].Status != model.StepUnknown || run.Error == nil || run.Error.Code != "JOB_LOST" {
		t.Fatalf("second lost should become unknown: %+v", run)
	}
	if !strings.Contains(run.Error.Message, "Processor restarted") || !strings.Contains(run.Error.Message, string(model.StepSealInput)) {
		t.Fatalf("expected clear restart reason, got: %q", run.Error.Message)
	}
	retried := h.control(run.ID, model.ActionRetry)
	if retried.Steps[0].Attempts[2].Status != model.StepQueued || retried.Status != model.RunRunning {
		t.Fatalf("manual retry after unknown: %+v", retried)
	}
}

func TestAutoRetryJobLostDisabledOrPausedOrOtherError(t *testing.T) {
	// Setting auto_retry_job_lost = 0 turns automatic retry off.
	h := newHarness(t)
	zero := int64(0)
	params := model.DefaultProcessingParameters()
	params.AutoRetryJobLost = &zero
	run := h.create(model.KindIngest, nil)
	run.Parameters = &params
	if _, err := h.store.Save(context.Background(), run); err != nil {
		t.Fatal(err)
	}
	h.worker.lostJobs[h.worker.last().JobID] = true
	run = h.tick(run.ID)
	if run.Status != model.RunUnknown || run.AutoRetries != 0 {
		t.Fatalf("auto_retry_job_lost=0 must not retry: status=%s auto_retries=%d", run.Status, run.AutoRetries)
	}

	// Non-JOB_LOST errors (e.g. JOB_REJECTED) never auto-retry.
	h2 := newHarness(t)
	h2.worker.submitErr = model.ErrJobRejected
	run2 := h2.create(model.KindIngest, nil)
	if run2.Status != model.RunFailed || run2.AutoRetries != 0 {
		t.Fatalf("JOB_REJECTED must fail without auto-retry: status=%s auto_retries=%d", run2.Status, run2.AutoRetries)
	}

	// A paused or cancel-requested run must not auto-retry on JOB_LOST.
	h3 := newHarness(t)
	run3 := h3.create(model.KindIngest, nil)
	jobID := h3.worker.last().JobID
	run3 = h3.control(run3.ID, model.ActionPause)
	h3.worker.lostJobs[jobID] = true
	run3 = h3.tick(run3.ID)
	if run3.Status != model.RunPaused || run3.AutoRetries != 0 {
		t.Fatalf("pause_requested must not auto-retry: status=%s auto_retries=%d", run3.Status, run3.AutoRetries)
	}
}

func TestGetRunReadsWithoutReconciling(t *testing.T) {
	h := newHarness(t)
	run := h.create(model.KindIngest, nil)
	h.worker.lostJobs[h.worker.last().JobID] = true
	// GetRun must only read the stored state and must not trigger reconciliation or talk to the worker.
	got, err := h.service.GetRun(context.Background(), run.ID)
	if err != nil {
		t.Fatalf("GetRun: %v", err)
	}
	if got.Status != model.RunRunning || got.AutoRetries != 0 || len(got.Steps[0].Attempts) != 1 {
		t.Fatalf("GetRun reconciled on read: %+v", got)
	}
}

func TestUnavailableWorkerTimesOutAndBusyWorkerIsRetried(t *testing.T) {
	h := newHarness(t)
	h.worker.submitErr = errors.Join(model.ErrWorkerBusy, errors.New("409"))
	run := h.create(model.KindIngest, nil)
	attempt := run.Steps[0].Attempts[0]
	if attempt.AcceptedAt != nil || attempt.UnavailableSince == nil || run.Status != model.RunRunning {
		t.Fatalf("busy: %+v", attempt)
	}
	h.worker.submitErr = nil
	run = h.tick(run.ID)
	if run.Steps[0].Attempts[0].AcceptedAt == nil || h.worker.last().JobID != attempt.JobID {
		t.Fatalf("resubmitted with the same job id: %+v", run.Steps[0].Attempts[0])
	}

	h.worker.getErr = model.ErrWorkerUnavailable
	run = h.tick(run.ID)
	if run.Status != model.RunRunning {
		t.Fatalf("short outage keeps the run: %s", run.Status)
	}
	h.now = h.now.Add(2 * time.Minute)
	run = h.tick(run.ID)
	if run.Status != model.RunUnknown || run.Error.Code != "WORKER_UNAVAILABLE" {
		t.Fatalf("timeout: %+v", run)
	}
}

func TestStaleSnapshotsAreIgnoredAndRejectedJobsFail(t *testing.T) {
	h := newHarness(t)
	run := h.create(model.KindIngest, nil)
	job := h.worker.last()
	h.worker.set(job.JobID, model.JobRunning, nil, nil)
	run = h.tick(run.ID)
	stale := h.worker.jobs[job.JobID]
	stale.State, stale.SnapshotRevision = model.JobQueued, 1
	h.worker.jobs[job.JobID] = stale
	run = h.tick(run.ID)
	if run.Steps[0].Status != model.StepRunning {
		t.Fatalf("stale snapshot applied: %s", run.Steps[0].Status)
	}

	h2 := newHarness(t)
	h2.worker.submitErr = errors.Join(model.ErrJobRejected, errors.New("422"))
	rejected := h2.create(model.KindIngest, nil)
	if rejected.Status != model.RunFailed || rejected.Error.Code != "JOB_REJECTED" {
		t.Fatalf("rejected: %+v", rejected)
	}
}

func TestCreateValidationIdempotencyAndReprocess(t *testing.T) {
	h := newHarness(t)
	ctx := context.Background()
	window := &model.Criteria{Sources: []string{"news"}, LastSeenFrom: h.now.Add(-time.Hour), LastSeenUntil: h.now}
	for _, tc := range []struct {
		key      string
		kind     model.Kind
		criteria *model.Criteria
		err      error
	}{
		{"bad", model.KindIngest, nil, model.ErrInvalidCommandID},
		{uuid.NewString(), model.KindIngest, nil, model.ErrInvalidCommandID},
	} {
		if _, _, err := h.service.CreateRun(ctx, tc.key, tc.kind, tc.criteria, nil); !errors.Is(err, tc.err) {
			t.Fatalf("%s: %v", tc.key, err)
		}
	}
	var validation *model.ValidationError
	for _, tc := range []struct {
		kind     model.Kind
		criteria *model.Criteria
	}{
		{"BATCH", nil}, {model.KindIngest, window}, {model.KindReprocess, nil},
		{model.KindReprocess, &model.Criteria{LastSeenFrom: h.now, LastSeenUntil: h.now}},
		{model.KindReprocess, &model.Criteria{Sources: []string{"myspace"}, LastSeenFrom: h.now.Add(-time.Hour), LastSeenUntil: h.now}},
	} {
		if _, _, err := h.service.CreateRun(ctx, key(), tc.kind, tc.criteria, nil); !errors.As(err, &validation) {
			t.Fatalf("%s %+v: %v", tc.kind, tc.criteria, err)
		}
	}

	command := key()
	run, created, err := h.service.CreateRun(ctx, command, model.KindReprocess, window, nil)
	if err != nil || !created || len(run.Steps) != 3 || run.Steps[1].Name != model.StepExtractOcr || run.Steps[2].Name != model.StepBuildDocuments {
		t.Fatalf("reprocess: %+v %v", run, err)
	}
	var seal model.JobInput
	if err := json.Unmarshal(h.worker.last().Input, &seal); err != nil || seal.Criteria == nil || seal.Criteria.Sources[0] != "news" || seal.PreviousOffsets != nil {
		t.Fatalf("reprocess seal input = %s", h.worker.last().Input)
	}
	if replay, created, err := h.service.CreateRun(ctx, command, model.KindReprocess, window, nil); err != nil || created || replay.ID != run.ID {
		t.Fatalf("replay: %v %v", created, err)
	}
	if _, _, err := h.service.CreateRun(ctx, command, model.KindIngest, nil, nil); !errors.Is(err, model.ErrIdempotencyKeyReused) {
		t.Fatalf("reused key: %v", err)
	}
	if _, _, err := h.service.CreateRun(ctx, key(), model.KindIngest, nil, nil); !errors.Is(err, model.ErrRunAlreadyActive) {
		t.Fatalf("second active: %v", err)
	}
	h.worker.complete(nil)
	h.tick(run.ID)
	var ocr model.JobInput
	if err := json.Unmarshal(h.worker.last().Input, &ocr); err != nil || ocr.Criteria == nil || ocr.Offsets != nil || h.worker.last().Step != model.StepExtractOcr {
		t.Fatalf("reprocess ocr input = %s", h.worker.last().Input)
	}
	h.worker.complete(nil)
	h.tick(run.ID)
	var build model.JobInput
	if err := json.Unmarshal(h.worker.last().Input, &build); err != nil || build.Criteria == nil || build.Offsets != nil || h.worker.last().Step != model.StepBuildDocuments {
		t.Fatalf("reprocess build input = %s", h.worker.last().Input)
	}
	if _, err := h.service.GetRun(ctx, "nope"); !errors.Is(err, model.ErrInvalidID) {
		t.Fatalf("invalid id: %v", err)
	}
}

func TestControlTransitions(t *testing.T) {
	cases := []struct {
		status model.RunStatus
		action string
		want   model.RunStatus
		ok     bool
	}{
		{model.RunRunning, model.ActionPause, model.RunPauseRequested, true},
		{model.RunQueued, model.ActionPause, model.RunPauseRequested, true},
		{model.RunPaused, model.ActionPause, model.RunPaused, false},
		{model.RunPaused, model.ActionResume, model.RunResumeRequested, true},
		{model.RunRunning, model.ActionResume, model.RunRunning, false},
		{model.RunPaused, model.ActionCancel, model.RunCancelRequested, true},
		{model.RunCancelRequested, model.ActionCancel, model.RunCancelRequested, false},
		{model.RunCompleted, model.ActionCancel, model.RunCompleted, false},
		{model.RunFailed, model.ActionRetry, model.RunQueued, true},
		{model.RunUnknown, model.ActionRetry, model.RunQueued, true},
		{model.RunCancelled, model.ActionRetry, model.RunCancelled, false},
		{model.RunRunning, "explode", model.RunRunning, false},
	}
	for _, tc := range cases {
		got, err := model.ControlTransition(tc.status, tc.action)
		if got != tc.want || (err == nil) != tc.ok {
			t.Errorf("%s/%s = %s, %v", tc.status, tc.action, got, err)
		}
	}
}

func TestSummaryBacklogFollowsLastCompletedIngest(t *testing.T) {
	h := newHarness(t)
	h.worker.marks = []model.Watermark{{Topic: "raw-news", Partition: 0, Low: 0, High: 10}}
	summary, err := h.service.Summary(context.Background())
	if err != nil || !summary.Backlog.Available || summary.Backlog.Pending != 10 {
		t.Fatalf("before any run: %+v %v", summary.Backlog, err)
	}
	run := h.create(model.KindIngest, nil)
	h.worker.complete(sealedOffsets)
	h.tick(run.ID)
	h.worker.complete(nil)
	h.tick(run.ID)
	h.worker.complete(nil)
	h.tick(run.ID)
	h.worker.complete(nil)
	h.tick(run.ID)
	summary, _ = h.service.Summary(context.Background())
	if summary.Backlog.Pending != 7 || summary.Backlog.Partitions[0].Next != 3 {
		t.Fatalf("after a completed run sealed to 3: %+v", summary.Backlog)
	}
	h.worker.marksErr = model.ErrWorkerUnavailable
	summary, err = h.service.Summary(context.Background())
	if err != nil || summary.Backlog.Available {
		t.Fatalf("worker down must only mark the backlog unavailable: %+v %v", summary.Backlog, err)
	}
}

// processingParameters returns the default rules; callers may change the copy.
func processingParameters() *model.ProcessingParameters {
	parameters := model.DefaultProcessingParameters()
	return &parameters
}

// drive completes every remaining step of a run in order and returns the submitted inputs per step.
func (h *harness) drive(id string) (model.PipelineRun, map[model.StepName]model.JobInput) {
	h.t.Helper()
	inputs := map[model.StepName]model.JobInput{}
	run := h.tick(id)
	for run.Status.IsActive() {
		var input model.JobInput
		if err := json.Unmarshal(h.worker.last().Input, &input); err != nil {
			h.t.Fatalf("decode input: %v", err)
		}
		inputs[h.worker.last().Step] = input
		h.worker.complete(nil)
		run = h.tick(id)
		run = h.tick(id)
	}
	return run, inputs
}

// processingStepNames is the expected Processing stage order.
var processingStepNames = []model.StepName{model.StepSelectDocuments, model.StepEmbedDocuments, model.StepFilterOffQuery,
	model.StepClusterDocuments, model.StepMatchTopics, model.StepReviewTopics, model.StepAnalyzeTopics, model.StepDetectTrends, model.StepUpdateTrends}

func TestEvaluateRunsProcessingWithSealedTimeAndSnapshot(t *testing.T) {
	params := processingParameters()
	h := newHarnessWith(t, params)
	at := h.now.Add(-48 * time.Hour)
	run, created, err := h.service.CreateRun(context.Background(), key(), model.KindEvaluate, nil, &at)
	if err != nil || !created {
		t.Fatalf("create: %v %v", created, err)
	}
	names := []model.StepName{}
	for _, step := range run.Steps {
		names = append(names, step.Name)
	}
	if !slices.Equal(names, append([]model.StepName{model.StepSealInput}, processingStepNames...)) {
		t.Fatalf("steps = %v", names)
	}
	params.Seed = 7 // a later config change must not affect the snapshot
	finished, inputs := h.drive(run.ID)
	if finished.Status != model.RunCompleted {
		t.Fatalf("status = %s", finished.Status)
	}
	if seal := inputs[model.StepSealInput]; seal.EvaluatedAt == nil || *seal.EvaluatedAt != "2026-11-10T08:00:00Z" || seal.Parameters != nil {
		t.Fatalf("seal input = %+v", seal)
	}
	for _, step := range processingStepNames {
		input, ok := inputs[step]
		if !ok {
			t.Fatalf("%s was not dispatched", step)
		}
		if input.EvaluatedAt == nil || *input.EvaluatedAt != "2026-11-10T08:00:00Z" || input.Parameters == nil || input.Parameters.Seed != 42 || input.Offsets != nil {
			t.Fatalf("%s input = %+v", step, input)
		}
	}
	earlier := at.Add(-time.Hour)
	if _, _, err := h.service.CreateRun(context.Background(), key(), model.KindEvaluate, nil, &earlier); !errors.Is(err, model.ErrEvaluationOutOfOrder) {
		t.Fatalf("out of order = %v", err)
	}
	if _, created, err := h.service.CreateRun(context.Background(), key(), model.KindEvaluate, nil, &at); err != nil || !created {
		t.Fatalf("same time must be accepted: %v", err)
	}
}

func TestIngestAppendsProcessingWhenEnabled(t *testing.T) {
	h := newHarnessWith(t, processingParameters())
	run := h.create(model.KindIngest, nil)
	if len(run.Steps) != 13 || run.Parameters == nil {
		t.Fatalf("steps = %d parameters = %v", len(run.Steps), run.Parameters)
	}
	finished, inputs := h.drive(run.ID)
	if finished.Status != model.RunCompleted || finished.Sealed.EvaluatedAt == nil {
		t.Fatalf("run = %+v", finished)
	}
	if input := inputs[model.StepDetectTrends]; input.EvaluatedAt == nil || *input.EvaluatedAt != "2026-11-12T08:00:00Z" {
		t.Fatalf("detect trends input = %+v", input)
	}
	if input := inputs[model.StepUpdateTrends]; input.EvaluatedAt == nil || *input.EvaluatedAt != "2026-11-12T08:00:00Z" {
		t.Fatalf("update trends input = %+v", input)
	}
	if plain := newHarness(t).create(model.KindIngest, nil); len(plain.Steps) != 4 || plain.Parameters != nil {
		t.Fatalf("disabled processing steps = %d", len(plain.Steps))
	}
}

func TestEvaluateValidation(t *testing.T) {
	ctx := context.Background()
	disabled := newHarness(t)
	past := disabled.now.Add(-time.Hour)
	if _, _, err := disabled.service.CreateRun(ctx, key(), model.KindEvaluate, nil, &past); !errors.Is(err, model.ErrProcessingNotConfigured) {
		t.Fatalf("disabled = %v", err)
	}
	h := newHarnessWith(t, processingParameters())
	future := h.now.Add(time.Minute)
	var validation *model.ValidationError
	for name, call := range map[string]func() error{
		"missing time": func() error { _, _, err := h.service.CreateRun(ctx, key(), model.KindEvaluate, nil, nil); return err },
		"future": func() error {
			_, _, err := h.service.CreateRun(ctx, key(), model.KindEvaluate, nil, &future)
			return err
		},
		"ingest time": func() error { _, _, err := h.service.CreateRun(ctx, key(), model.KindIngest, nil, &past); return err },
	} {
		if err := call(); !errors.As(err, &validation) {
			t.Fatalf("%s: %v", name, err)
		}
	}
}

// TestRetryRejectsRetiredStep keeps a run that failed at a step removed from the
// definition (DISCOVER_TOPICS) as history instead of dispatching a job the worker rejects.
func TestRetryRejectsRetiredStep(t *testing.T) {
	h := newHarnessWith(t, processingParameters())
	ctx := context.Background()
	at := h.now.Add(-time.Hour)
	run := model.NewRun(key(), key(), model.KindEvaluate, nil, &at, processingParameters(), h.now)
	run.Steps = []model.Step{
		{Name: model.StepSealInput, Stage: model.StagePreprocessing, Status: model.StepCompleted, Attempts: []model.Attempt{}},
		{Name: model.StepEmbedDocuments, Stage: model.StageProcessing, Status: model.StepCompleted, Attempts: []model.Attempt{}},
		{Name: "DISCOVER_TOPICS", Stage: model.StageProcessing, Status: model.StepFailed, Attempts: []model.Attempt{{Number: 1, Status: model.StepFailed}}},
		{Name: model.StepUpdateTrends, Stage: model.StageProcessing, Status: model.StepPending, Attempts: []model.Attempt{}},
	}
	run.Status, run.Error = model.RunFailed, &model.RunError{Code: "STEP_FAILED"}
	h.store.runs[run.ID] = cloneRun(run)

	if _, err := h.service.Control(ctx, run.ID, model.ActionRetry, 0); !errors.Is(err, model.ErrStepRetired) {
		t.Fatalf("retry retired step = %v", err)
	}
	stored, _ := h.store.FindByID(ctx, run.ID)
	if stored.Status != model.RunFailed || stored.ControlRevision != 0 || len(h.worker.commands) != 0 {
		t.Fatalf("retired retry changed the run: %s revision=%d commands=%d", stored.Status, stored.ControlRevision, len(h.worker.commands))
	}
	if _, err := h.service.Control(ctx, run.ID, model.ActionCancel, 0); !errors.Is(err, model.ErrControlConflict) {
		t.Fatalf("other actions keep their rules: %v", err)
	}
	if _, err := h.service.Control(ctx, key(), model.ActionRetry, 0); !errors.Is(err, model.ErrRunNotFound) {
		t.Fatalf("missing run = %v", err)
	}
}

// TestScheduledIngestRunsOncePerSlot starts one SCHEDULED INGEST per slot and waits while another run is active.
func TestScheduledIngestRunsOncePerSlot(t *testing.T) {
	h := newHarness(t)
	slot := time.Date(2026, 11, 12, 6, 0, 0, 0, time.UTC)
	run, created, err := h.service.CreateScheduledIngest(context.Background(), slot)
	if err != nil || !created || run.Trigger != model.TriggerScheduled || run.ScheduledFor == nil || !run.ScheduledFor.Equal(slot) || run.Kind != model.KindIngest {
		t.Fatalf("scheduled run = %+v created=%v err=%v", run, created, err)
	}
	again, created, err := h.service.CreateScheduledIngest(context.Background(), slot)
	if err != nil || created || again.ID != run.ID {
		t.Fatalf("same slot created again: %+v %v %v", again, created, err)
	}
	if _, _, err := h.service.CreateScheduledIngest(context.Background(), slot.Add(6*time.Hour)); !errors.Is(err, model.ErrRunAlreadyActive) {
		t.Fatalf("next slot while the first run is active: %v", err)
	}
}

// GetClusterMap supplies map fixtures for pipeline tests.
func (noDocuments) GetClusterMap(context.Context, string) (model.ClusterMap, error) {
	return model.ClusterMap{}, model.ErrClusterMapNotFound
}
