// Package service orchestrates pipeline runs: it owns run state and dispatches
// one Processor job per step attempt, like the scraper run tracker.
package service

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/giakiet05/thesis/apps/server/internal/apicache"
	"github.com/giakiet05/thesis/apps/server/internal/events"
	"log/slog"
	"slices"
	"sync"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"github.com/google/uuid"
)

// RunStore persists pipeline runs with optimistic concurrency.
type RunStore interface {
	Create(context.Context, model.PipelineRun) (model.PipelineRun, bool, error)
	FindByID(context.Context, string) (model.PipelineRun, error)
	List(context.Context, model.RunListOptions) (model.Page[model.PipelineRun], error)
	ListActive(context.Context) ([]model.PipelineRun, error)
	Latest(context.Context) (*model.PipelineRun, error)
	Active(context.Context) (*model.PipelineRun, error)
	LatestCompletedIngest(context.Context) (*model.PipelineRun, error)
	LatestEvaluatedAt(context.Context, string, *time.Time) (*time.Time, error)
	Save(context.Context, model.PipelineRun) (model.PipelineRun, error)
	WorkedTimes(context.Context, []string) (map[string]model.Worked, error)
	RequestControl(context.Context, string, int64, string, time.Time) (model.PipelineRun, error)
	FindScheduled(context.Context, model.Kind, time.Time) (*model.PipelineRun, error)
}

// DocumentReader reads Processor-written data.
type DocumentReader interface {
	Summary(context.Context) (model.Summary, error)
	ListDocuments(context.Context, model.DocumentListOptions) (model.Page[model.ItemDocument], error)
	GetDocument(context.Context, string) (model.DocumentDetail, error)
	GetClusterMap(context.Context, string) (model.ClusterMap, error)
}

// Worker is the private Processor job API.
type Worker interface {
	Submit(context.Context, model.JobCommand) (model.JobSnapshot, error)
	Get(context.Context, string) (model.JobSnapshot, error)
	Cancel(context.Context, string, int64) (model.JobSnapshot, error)
	Watermarks(context.Context) ([]model.Watermark, error)
	OffsetsAt(context.Context, string) ([]model.PartitionOffset, error)
	Models(context.Context) (*model.LanguageModels, error)
}

// SourceHealth reads when each source was last crawled successfully.
type SourceHealth interface {
	LastSuccess(context.Context) (map[string]time.Time, error)
}

// Options bounds tracker timing.
type Options struct {
	// PollInterval is the tracker period.
	PollInterval time.Duration
	// UnavailableTimeout turns a job the worker cannot confirm into UNKNOWN.
	UnavailableTimeout time.Duration
	// Processing is snapshotted into new runs; nil disables the Processing stage and EVALUATE runs.
	Processing *model.ProcessingParameters
	// Resets stores Kafka read-point resets; nil disables them and INGEST continues from the last ingest run.
	Resets OffsetResetStore
	// Backtests stores backtest series (dev mode, ADR-0020); nil disables them.
	Backtests BacktestStore
	// Config stores the editable processing configuration (v0.5 round 2); nil snapshots Processing as is.
	Config ConfigStore
	// Schedule stores the automatic INGEST schedule (v0.6 round 0); nil uses IngestDefaults as is.
	Schedule ScheduleStore
	// IngestDefaults seeds the stored schedule on its first read.
	IngestDefaults model.IngestSchedule
	// DevTools resets analytics and measures the re-cluster window (v0.6 round 1); nil disables both.
	DevTools DevToolsStore
	// Events announces schedule, configuration and analytics changes to dashboards (v0.6 round 2); nil sends nothing.
	Events events.Publisher
	// Sources supplies the last successful crawl of each source to INGEST runs; nil makes the worker treat every
	// source as alive.
	Sources SourceHealth
	// Details pins runs and expires the detail of old live runs; nil keeps every detail forever.
	Details RunDetailStore
}

// publish sends a change notice when an event publisher is configured.
func (s *Service) publish(event events.Event) {
	if s.options.Events != nil {
		s.options.Events.Publish(event)
	}
}

// DevToolsStore resets Processing-derived analytics and measures the documents a re-cluster would see.
type DevToolsStore interface {
	ResetAnalytics(ctx context.Context, id string, includeBacktests bool, at time.Time) (model.AnalyticsReset, error)
	LatestResetAt(ctx context.Context) (*time.Time, error)
	ListResets(ctx context.Context, limit int64) ([]model.AnalyticsReset, error)
	ReclusterWindow(ctx context.Context, at *time.Time, now time.Time) (model.ReclusterPreview, error)
}

// ScheduleStore keeps the automatic INGEST schedule, seeded from the environment.
type ScheduleStore interface {
	Current(ctx context.Context, defaults model.IngestSchedule, now time.Time) (model.IngestSchedule, error)
	Update(ctx context.Context, expectedRevision int64, next model.IngestSchedule) error
}

// ConfigStore keeps the current processing configuration, seeded from the environment, and its history.
type ConfigStore interface {
	Current(ctx context.Context, defaults model.ProcessingParameters, now time.Time) (model.ProcessingConfig, error)
	Update(ctx context.Context, expectedRevision int64, next model.ProcessingConfig, entry model.ConfigRevision) error
	History(ctx context.Context, limit int64) ([]model.ConfigRevision, error)
}

// Service creates, controls and reconciles pipeline runs.
type Service struct {
	runs     RunStore
	docs     DocumentReader
	worker   Worker
	logger   *slog.Logger
	options  Options
	now      func() time.Time
	newID    func() string
	apiCache *apicache.Manager
	summary  summaryCache
}

// New validates dependencies without performing I/O.
func New(runs RunStore, docs DocumentReader, worker Worker, logger *slog.Logger, options Options) (*Service, error) {
	if runs == nil || docs == nil || worker == nil || logger == nil {
		return nil, errors.New("pipeline store, document reader, worker and logger are required")
	}
	if options.PollInterval <= 0 || options.UnavailableTimeout <= 0 {
		return nil, errors.New("pipeline poll interval and unavailable timeout must be positive")
	}
	return &Service{runs: runs, docs: docs, worker: worker, logger: logger, options: options,
		now:   func() time.Time { return time.Now().UTC().Truncate(time.Millisecond) },
		newID: func() string { return uuid.Must(uuid.NewV7()).String() }}, nil
}

// CreateRun accepts an idempotent manual run request; evaluatedAt is required for EVALUATE only.
//
// Returns the run and true when newly created. Errors: ErrInvalidCommandID, ValidationError,
// ErrProcessingNotConfigured, ErrEvaluationOutOfOrder, ErrIdempotencyKeyReused, ErrRunAlreadyActive, database errors.
func (s *Service) CreateRun(ctx context.Context, commandID string, kind model.Kind, criteria *model.Criteria, evaluatedAt *time.Time) (model.PipelineRun, bool, error) {
	return s.CreateRunWithOverrides(ctx, commandID, kind, criteria, evaluatedAt, nil)
}

// CreateRunWithOverrides is CreateRun with some processing parameters replaced for this run only.
//
// Overrides use the keys of model.ConfigFields and the same ranges as the configuration form; they are
// applied to the current configuration and never stored back into it. A replay with the same key
// returns the original run whatever the overrides are.
func (s *Service) CreateRunWithOverrides(ctx context.Context, commandID string, kind model.Kind, criteria *model.Criteria, evaluatedAt *time.Time, overrides map[string]any) (model.PipelineRun, bool, error) {
	if !isCanonicalUUID(commandID, 7) {
		return model.PipelineRun{}, false, model.ErrInvalidCommandID
	}
	evaluatedAt = utcPointer(evaluatedAt)
	if err := validateRequest(kind, criteria, evaluatedAt, s.now()); err != nil {
		return model.PipelineRun{}, false, err
	}
	if kind == model.KindEvaluate {
		if s.options.Processing == nil {
			return model.PipelineRun{}, false, model.ErrProcessingNotConfigured
		}
		since, err := s.latestResetAt(ctx)
		if err != nil {
			return model.PipelineRun{}, false, err
		}
		latest, err := s.runs.LatestEvaluatedAt(ctx, "", since)
		if err != nil {
			return model.PipelineRun{}, false, err
		}
		if latest != nil && evaluatedAt.Before(*latest) {
			return model.PipelineRun{}, false, model.ErrEvaluationOutOfOrder
		}
	}
	parameters, revision, err := s.currentSnapshot(ctx)
	if err != nil {
		return model.PipelineRun{}, false, err
	}
	var applied []model.ConfigChange
	if len(overrides) > 0 {
		if parameters == nil {
			return model.PipelineRun{}, false, model.ErrProcessingNotConfigured
		}
		overridden, changes, err := model.ApplyConfigChanges(*parameters, overrides)
		if err != nil {
			return model.PipelineRun{}, false, err
		}
		parameters, applied = &overridden, changes
	}
	candidate := model.NewRun(s.newID(), commandID, kind, criteria, evaluatedAt, parameters, s.now())
	if parameters != nil {
		candidate.ConfigRevision, candidate.Overrides = revision, applied
	}
	run, created, err := s.runs.Create(ctx, candidate)
	if err != nil {
		return run, false, err
	}
	if !created {
		if !run.SameCommand(kind, criteria, evaluatedAt) {
			return model.PipelineRun{}, false, model.ErrIdempotencyKeyReused
		}
		return run, false, nil
	}
	s.logger.InfoContext(ctx, "pipeline run created", "run_id", run.ID, "kind", run.Kind)
	return s.advanceBestEffort(ctx, run), true, nil
}

// CreateScheduledIngest starts the INGEST run of one schedule slot unless the slot already has a run.
//
// Parameters:
//   - slot: due time of the slot, stored as `scheduled_for`.
//
// Returns the run and whether it was created; ErrRunAlreadyActive when another pipeline run is
// unfinished (the caller retries the slot later).
func (s *Service) CreateScheduledIngest(ctx context.Context, slot time.Time) (model.PipelineRun, bool, error) {
	slot = slot.UTC()
	existing, err := s.runs.FindScheduled(ctx, model.KindIngest, slot)
	if err != nil {
		return model.PipelineRun{}, false, err
	}
	if existing != nil {
		return *existing, false, nil
	}
	parameters, err := s.currentParameters(ctx)
	if err != nil {
		return model.PipelineRun{}, false, err
	}
	run := model.NewRun(s.newID(), s.newID(), model.KindIngest, nil, nil, parameters, s.now())
	run.Trigger, run.ScheduledFor = model.TriggerScheduled, &slot
	run, created, err := s.runs.Create(ctx, run)
	if err != nil || !created {
		return run, false, err
	}
	s.logger.InfoContext(ctx, "scheduled pipeline run created", "run_id", run.ID, "kind", run.Kind, "slot", slot)
	return s.advanceBestEffort(ctx, run), true, nil
}

// RunIngestSchedule starts the latest INGEST slot of the stored schedule, checking every interval until ctx is cancelled.
//
// The schedule is read on every check, so enabling, disabling or moving it applies without a restart.
// Only the latest slot is considered, so slots missed while the server was down are not replayed; a slot
// due before the schedule's last change is skipped, so enabling or moving it never starts a run at once.
// A slot blocked by an unfinished run is retried on later checks.
func (s *Service) RunIngestSchedule(ctx context.Context, interval time.Duration) {
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	var waiting time.Time
	for {
		s.checkIngestSchedule(ctx, &waiting)
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}

// checkIngestSchedule creates the due INGEST run of one check; waiting remembers the slot already
// reported as blocked so the log is written once per slot.
func (s *Service) checkIngestSchedule(ctx context.Context, waiting *time.Time) {
	current, err := s.currentSchedule(ctx)
	if err != nil {
		if ctx.Err() == nil {
			s.logger.ErrorContext(ctx, "read ingest schedule failed", "error", err)
		}
		return
	}
	if !current.Enabled {
		return
	}
	plan, err := current.Plan()
	if err != nil {
		s.logger.ErrorContext(ctx, "stored ingest schedule is invalid", "revision", current.Revision, "error", err)
		return
	}
	slot := plan.Latest(s.now())
	if slot.Before(current.UpdatedAt) {
		return
	}
	_, created, err := s.CreateScheduledIngest(ctx, slot)
	switch {
	case errors.Is(err, model.ErrRunAlreadyActive):
		if !waiting.Equal(slot) {
			*waiting = slot
			s.logger.InfoContext(ctx, "scheduled ingest waits for the active pipeline run", "slot", slot)
		}
	case err != nil && ctx.Err() == nil:
		s.logger.ErrorContext(ctx, "scheduled ingest failed", "slot", slot, "error", err)
	case created:
		*waiting = time.Time{}
	}
}

// GetRun returns the stored run without reconciling in the HTTP request; the background loop reconciles active runs.
func (s *Service) GetRun(ctx context.Context, id string) (model.PipelineRun, error) {
	if !isCanonicalUUID(id, 0) {
		return model.PipelineRun{}, model.ErrInvalidID
	}
	return s.runs.FindByID(ctx, id)
}

// ListRuns returns run history newest first.
func (s *Service) ListRuns(ctx context.Context, options model.RunListOptions) (model.Page[model.PipelineRun], error) {
	return s.runs.List(ctx, options)
}

// Control records pause, resume, cancel or retry with compare-and-set, then reconciles immediately.
func (s *Service) Control(ctx context.Context, id, action string, expected int64) (model.PipelineRun, error) {
	if !isCanonicalUUID(id, 0) {
		return model.PipelineRun{}, model.ErrInvalidID
	}
	if expected < 0 {
		return model.PipelineRun{}, model.NewValidationError("expected_control_revision", "must be non-negative")
	}
	if action == model.ActionRetry {
		if err := s.checkRetryable(ctx, id); err != nil {
			return model.PipelineRun{}, err
		}
	}
	run, err := s.runs.RequestControl(ctx, id, expected, action, s.now())
	if err != nil {
		return run, err
	}
	s.logger.InfoContext(ctx, "pipeline control requested", "run_id", run.ID, "action", action, "control_revision", run.ControlRevision)
	if !run.Status.IsActive() {
		return run, nil
	}
	return s.advanceBestEffort(ctx, run), nil
}

// checkRetryable rejects retrying a FAILED or UNKNOWN run whose unfinished step
// was retired from the pipeline definition, because the worker would reject the job.
//
// Returns ErrStepRetired for such a run, the store error when the run cannot be
// read, and nil otherwise (other invalid retries are left to RequestControl).
func (s *Service) checkRetryable(ctx context.Context, id string) error {
	run, err := s.runs.FindByID(ctx, id)
	if err != nil {
		return err
	}
	if run.Status != model.RunFailed && run.Status != model.RunUnknown {
		return nil
	}
	if step := run.RetiredStep(); step != nil {
		s.logger.WarnContext(ctx, "pipeline retry rejected for retired step", "run_id", run.ID, "step", step.Name)
		return fmt.Errorf("retry run %s at step %s: %w", run.ID, step.Name, model.ErrStepRetired)
	}
	return nil
}

// Summary joins data volumes with the latest and active runs and the Kafka ingest backlog.
// An unreachable worker or broker only marks the backlog unavailable.
func (s *Service) Summary(ctx context.Context) (model.RunSummary, error) {
	latest, err := s.runs.Latest(ctx)
	if err != nil {
		return model.RunSummary{}, err
	}
	active, err := s.runs.Active(ctx)
	if err != nil {
		return model.RunSummary{}, err
	}
	data, err := s.documentSummary(ctx, latest)
	if err != nil {
		return model.RunSummary{}, err
	}
	summary := model.RunSummary{Data: data, LatestRun: latest, ActiveRun: active}
	offsets, err := s.readFrom(ctx)
	if err != nil {
		return model.RunSummary{}, err
	}
	marks, err := s.worker.Watermarks(ctx)
	if err != nil {
		s.logger.WarnContext(ctx, "kafka backlog unavailable", "error", err)
		return summary, nil
	}
	summary.Backlog = model.ComputeBacklog(marks, offsets)
	return summary, nil
}

// summaryCacheTTL bounds how long the document counts of the summary are reused.
const summaryCacheTTL = 30 * time.Second

// summaryCache keeps the expensive part of the summary: the aggregation over every stored document.
type summaryCache struct {
	mu   sync.Mutex
	at   time.Time
	key  string
	data model.Summary
}

// documentSummary returns the document counts, aggregated at most every summaryCacheTTL or when the latest
// run changed (a finished INGEST or REPROCESS changes them), so dashboards that reload the summary on every
// event do not repeat the aggregation (plan v0.6, S4). Kafka watermarks stay live: they are cheap.
func (s *Service) documentSummary(ctx context.Context, latest *model.PipelineRun) (model.Summary, error) {
	key := ""
	if latest != nil {
		key = latest.ID + ":" + string(latest.Status)
	}
	if s.apiCache != nil {
		return apicache.Read(ctx, s.apiCache, "pipeline:document-summary:"+key, summaryCacheTTL, func(c context.Context) (model.Summary, error) { return s.docs.Summary(c) })
	}
	s.summary.mu.Lock()
	defer s.summary.mu.Unlock()
	if !s.summary.at.IsZero() && s.summary.key == key && s.now().Sub(s.summary.at) < summaryCacheTTL {
		return s.summary.data, nil
	}
	data, err := s.docs.Summary(ctx)
	if err != nil {
		return model.Summary{}, err
	}
	s.summary.at, s.summary.key, s.summary.data = s.now(), key, data
	return data, nil
}

// ListDocuments caches one validated, paginated document query through the shared API cache.
//
// @param ctx Request context.
// @param options Pagination and filter parameters.
// @returns One page of item documents, or a validation/storage error.
func (s *Service) ListDocuments(ctx context.Context, options model.DocumentListOptions) (model.Page[model.ItemDocument], error) {
	if err := model.ValidateDocumentListOptions(options); err != nil {
		return model.Page[model.ItemDocument]{}, err
	}
	if s.apiCache == nil {
		return s.docs.ListDocuments(ctx, options)
	}
	key, err := json.Marshal(options)
	if err != nil {
		return model.Page[model.ItemDocument]{}, err
	}
	return apicache.Read(ctx, s.apiCache, "pipeline:documents:list:"+string(key), summaryCacheTTL, func(c context.Context) (model.Page[model.ItemDocument], error) {
		return s.docs.ListDocuments(c, options)
	})
}

// GetDocument caches one document detail read through the shared API cache.
//
// @param ctx Request context.
// @param id Canonical UUID of the item document.
// @returns The document with its content item and recent observations, or ErrInvalidID/ErrDocumentNotFound.
func (s *Service) GetDocument(ctx context.Context, id string) (model.DocumentDetail, error) {
	if !isCanonicalUUID(id, 0) {
		return model.DocumentDetail{}, model.ErrInvalidID
	}
	if s.apiCache == nil {
		return s.docs.GetDocument(ctx, id)
	}
	return apicache.Read(ctx, s.apiCache, "pipeline:documents:detail:"+id, summaryCacheTTL, func(c context.Context) (model.DocumentDetail, error) {
		return s.docs.GetDocument(c, id)
	})
}

// Run reconciles active runs until ctx is cancelled; the application owns its lifetime.
func (s *Service) Run(ctx context.Context) {
	ticker := time.NewTicker(s.options.PollInterval)
	defer ticker.Stop()
	for {
		runs, err := s.runs.ListActive(ctx)
		if err != nil && ctx.Err() == nil {
			s.logger.ErrorContext(ctx, "list active pipeline runs failed", "error", err)
		}
		for _, run := range runs {
			if ctx.Err() != nil {
				return
			}
			if _, err := s.advance(ctx, run); err != nil && ctx.Err() == nil {
				s.logger.WarnContext(ctx, "reconcile pipeline run failed", "run_id", run.ID, "error", err)
			}
		}
		if err := s.advanceBacktests(ctx); err != nil && ctx.Err() == nil {
			s.logger.WarnContext(ctx, "advance backtest series failed", "error", err)
		}
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}

// advanceBestEffort reconciles once and keeps the stored run when reconciliation fails.
func (s *Service) advanceBestEffort(ctx context.Context, run model.PipelineRun) model.PipelineRun {
	advanced, err := s.advance(ctx, run)
	if err != nil {
		if ctx.Err() == nil {
			s.logger.WarnContext(ctx, "reconcile pipeline run failed", "run_id", run.ID, "error", err)
		}
		return run
	}
	return advanced
}

// maxTransitions bounds work per reconciliation (e.g. complete step, then dispatch the next).
const maxTransitions = 6

// advance synchronizes the in-flight job and applies state transitions, saving each change.
func (s *Service) advance(ctx context.Context, run model.PipelineRun) (model.PipelineRun, error) {
	for range maxTransitions {
		if !run.Status.IsActive() {
			return run, nil
		}
		before, err := json.Marshal(run)
		if err != nil {
			return run, fmt.Errorf("snapshot pipeline run: %w", err)
		}
		next := cloneRun(run)
		if err := s.syncJob(ctx, &next); err != nil {
			return run, err
		}
		if err := s.transition(ctx, &next); err != nil {
			return run, err
		}
		after, err := json.Marshal(next)
		if err != nil {
			return run, fmt.Errorf("snapshot pipeline run: %w", err)
		}
		if string(before) == string(after) {
			return run, nil
		}
		next.UpdatedAt = s.now()
		saved, err := s.runs.Save(ctx, next)
		if errors.Is(err, model.ErrControlConflict) {
			// Another writer (control request or tracker) won; continue from its state.
			if run, err = s.runs.FindByID(ctx, run.ID); err != nil {
				return run, err
			}
			continue
		}
		if err != nil {
			return run, err
		}
		run = saved
	}
	return run, nil
}

// syncJob talks to the worker about the current step's in-flight attempt.
func (s *Service) syncJob(ctx context.Context, run *model.PipelineRun) error {
	step := run.CurrentStep()
	if step == nil {
		return nil
	}
	attempt := step.LastAttempt()
	if attempt == nil || !attempt.Status.IsInFlight() {
		return nil
	}
	var snapshot model.JobSnapshot
	var err error
	switch {
	case run.Status == model.RunCancelRequested && attempt.CancelRevision < run.ControlRevision:
		snapshot, err = s.worker.Cancel(ctx, attempt.JobID, run.ControlRevision)
		if errors.Is(err, model.ErrControlConflict) {
			// The job already finished; read its real outcome.
			snapshot, err = s.worker.Get(ctx, attempt.JobID)
		}
		if err == nil || errors.Is(err, model.ErrJobNotFound) {
			attempt.CancelRevision = run.ControlRevision
		}
	case attempt.AcceptedAt == nil:
		snapshot, err = s.worker.Submit(ctx, model.JobCommand{JobID: attempt.JobID, RunID: run.ID, Step: step.Name, AttemptNumber: attempt.Number, Input: attempt.Input})
	default:
		snapshot, err = s.worker.Get(ctx, attempt.JobID)
	}
	if ctx.Err() != nil {
		return ctx.Err()
	}
	switch {
	case err == nil:
		if !snapshot.ValidFor(*attempt, run.ID, step.Name) {
			s.markUnavailable(attempt, step.Name, "INVALID_SNAPSHOT")
			return nil
		}
		applySnapshot(run, step, attempt, snapshot)
	case errors.Is(err, model.ErrJobNotFound):
		if attempt.AcceptedAt == nil && run.Status == model.RunCancelRequested {
			// Never accepted, and no further submission will happen: safe to cancel.
			s.finishAttempt(attempt, model.StepCancelled, nil)
		} else {
			// The worker lost the job (restart); its outcome cannot be confirmed.
			s.finishAttempt(attempt, model.StepUnknown, &model.RunError{Code: "JOB_LOST", Message: fmt.Sprintf("Processor restarted while running step %s; job state was lost.", step.Name)})
		}
	case errors.Is(err, model.ErrJobRejected):
		s.finishAttempt(attempt, model.StepFailed, &model.RunError{Code: "JOB_REJECTED", Message: "The worker rejected the job command."})
	case errors.Is(err, model.ErrWorkerBusy), errors.Is(err, model.ErrWorkerUnavailable):
		s.markUnavailable(attempt, step.Name, "WORKER_UNAVAILABLE")
	default:
		return err
	}
	step.Status = attempt.Status
	return nil
}

// markUnavailable starts or checks the unavailability window of an attempt.
func (s *Service) markUnavailable(attempt *model.Attempt, step model.StepName, code string) {
	now := s.now()
	if attempt.UnavailableSince == nil {
		attempt.UnavailableSince = &now
		return
	}
	if now.Sub(*attempt.UnavailableSince) >= s.options.UnavailableTimeout {
		s.finishAttempt(attempt, model.StepUnknown, &model.RunError{Code: code, Message: fmt.Sprintf("Processor stopped responding while running step %s.", step)})
	}
}

// finishAttempt sets a terminal attempt state decided by the Backend.
func (s *Service) finishAttempt(attempt *model.Attempt, status model.StepStatus, failure *model.RunError) {
	now := s.now()
	attempt.Status, attempt.Error, attempt.FinishedAt, attempt.UnavailableSince = status, failure, &now, nil
}

// applySnapshot copies a newer worker snapshot into the attempt and stores step output.
func applySnapshot(run *model.PipelineRun, step *model.Step, attempt *model.Attempt, snapshot model.JobSnapshot) {
	if snapshot.SnapshotRevision < attempt.SnapshotRevision {
		return
	}
	status, _ := snapshot.State.StepStatus()
	accepted := snapshot.AcceptedAt.UTC()
	attempt.SnapshotRevision, attempt.Status, attempt.AcceptedAt = snapshot.SnapshotRevision, status, &accepted
	attempt.StartedAt, attempt.FinishedAt = utcPointer(snapshot.StartedAt), utcPointer(snapshot.FinishedAt)
	attempt.Progress, attempt.Error, attempt.UnavailableSince = snapshot.Progress, snapshot.Error, nil
	if snapshot.Result == nil {
		return
	}
	attempt.Counts = snapshot.Result.Counts
	if snapshot.Result.PeakRSSMB != nil {
		peak := *snapshot.Result.PeakRSSMB
		attempt.PeakRSSMB = &peak
	}
	run.PreprocessingVersion = snapshot.Result.PreprocessingVersion
	if step.Name == model.StepSealInput {
		run.Sealed = sealedFrom(snapshot.Result.Output)
	}
}

// transition applies run-level rules after the in-flight job was synchronized.
func (s *Service) transition(ctx context.Context, run *model.PipelineRun) error {
	if run.Status == model.RunResumeRequested {
		run.Status = model.RunRunning
	}
	step := run.CurrentStep()
	var attempt *model.Attempt
	if step != nil {
		attempt = step.LastAttempt()
	}
	switch {
	case step == nil:
		// Completed work wins over late pause or cancel requests.
		s.finishRun(run, model.RunCompleted, nil)
	case attempt != nil && attempt.Status.IsInFlight():
		if run.Status == model.RunQueued {
			run.Status = model.RunRunning
		}
	case attempt != nil && step.Status == model.StepFailed && run.Status != model.RunQueued:
		if run.Status == model.RunCancelRequested {
			s.finishRun(run, model.RunCancelled, nil)
		} else {
			s.finishRun(run, model.RunFailed, attempt.Error)
		}
	case attempt != nil && step.Status == model.StepUnknown && run.Status != model.RunQueued:
		switch {
		case run.Status == model.RunCancelRequested:
			s.finishRun(run, model.RunCancelled, nil)
		case run.Status == model.RunPauseRequested:
			run.Status = model.RunPaused
		case run.Status == model.RunPaused:
		case attempt.Error != nil && attempt.Error.Code == "JOB_LOST" && run.AutoRetries < run.Parameters.AutoRetryJobLostLimit():
			run.AutoRetries++
			run.AutoRetriedStep = step.Name
			s.logger.InfoContext(ctx, "auto-retrying pipeline step after processor restart", "run_id", run.ID, "step", step.Name, "auto_retries", run.AutoRetries)
			return s.dispatch(ctx, run, step)
		default:
			s.finishRun(run, model.RunUnknown, attempt.Error)
		}
	case attempt != nil && step.Status == model.StepCancelled && run.Status != model.RunQueued:
		if run.Status == model.RunCancelRequested {
			s.finishRun(run, model.RunCancelled, nil)
		} else {
			s.finishRun(run, model.RunFailed, &model.RunError{Code: "JOB_CANCELLED", Message: "The worker cancelled the job unexpectedly."})
		}
	case run.Status == model.RunCancelRequested:
		s.finishRun(run, model.RunCancelled, nil)
	case run.Status == model.RunPauseRequested:
		run.Status = model.RunPaused
	case run.Status == model.RunPaused:
	default:
		return s.dispatch(ctx, run, step)
	}
	return nil
}

// dispatch records a new attempt for the step; the next reconciliation submits it.
func (s *Service) dispatch(ctx context.Context, run *model.PipelineRun, step *model.Step) error {
	input, err := s.jobInput(ctx, run, step.Name)
	if err != nil {
		return err
	}
	now := s.now()
	step.Attempts = append(step.Attempts, model.Attempt{Number: int64(len(step.Attempts) + 1), JobID: s.newID(), Status: model.StepQueued, Input: input, DispatchedAt: now})
	step.Status, run.Status = model.StepQueued, model.RunRunning
	if run.StartedAt == nil {
		run.StartedAt = &now
	}
	s.logger.InfoContext(ctx, "pipeline step dispatched", "run_id", run.ID, "step", step.Name, "attempt", len(step.Attempts))
	return nil
}

// jobInput derives the immutable worker input of a step from run state.
func (s *Service) jobInput(ctx context.Context, run *model.PipelineRun, step model.StepName) (json.RawMessage, error) {
	input := model.JobInput{Kind: run.Kind}
	switch {
	case step.IsProcessing():
		if run.Sealed == nil || run.Sealed.EvaluatedAt == nil || run.Parameters == nil {
			return nil, fmt.Errorf("run %s has no sealed evaluation time or parameters for %s", run.ID, step)
		}
		evaluated := run.Sealed.EvaluatedAt.UTC().Format(time.RFC3339Nano)
		input.EvaluatedAt, input.Parameters = &evaluated, run.Parameters
		if step == model.StepDetectTrends || step == model.StepUpdateTrends {
			// Both steps read the times sealed with the run, so a retry hours later decides the same.
			input.SourceLastSuccess = crawlTimes(run.Sealed.SourceLastSuccess)
		}
	case step == model.StepSealInput && run.Kind == model.KindEvaluate:
		evaluated := run.EvaluatedAt.UTC().Format(time.RFC3339Nano)
		input.EvaluatedAt = &evaluated
	case step == model.StepSealInput && run.Kind == model.KindIngest:
		from, err := s.readFrom(ctx)
		if err != nil {
			return nil, err
		}
		input.PreviousOffsets = from
		if s.options.Sources != nil {
			success, err := s.options.Sources.LastSuccess(ctx)
			if err != nil {
				return nil, err
			}
			input.SourceLastSuccess = crawlTimes(success)
		}
	case run.Kind == model.KindReprocess:
		input.Criteria = criteriaInput(run.Criteria)
	default:
		if run.Sealed == nil {
			return nil, fmt.Errorf("run %s has no sealed input for %s", run.ID, step)
		}
		input.Offsets = append([]model.Offset{}, run.Sealed.Offsets...)
	}
	if step == model.StepStoreObservations || step == model.StepBuildDocuments {
		// The analysis window bounds the age of stored posts, and the document rules apply, also while the Processing
		// stage is off.
		parameters := model.DefaultProcessingParameters()
		if run.Parameters != nil {
			parameters = *run.Parameters
		}
		input.Parameters = &parameters
	}
	data, err := json.Marshal(input)
	if err != nil {
		return nil, fmt.Errorf("encode job input: %w", err)
	}
	return data, nil
}

// crawlTimes renders crawl times for the worker; nil stays nil, so the worker treats every source as alive.
func crawlTimes(times map[string]time.Time) map[string]string {
	if times == nil {
		return nil
	}
	formatted := make(map[string]string, len(times))
	for source, at := range times {
		formatted[source] = at.UTC().Format(time.RFC3339Nano)
	}
	return formatted
}

// finishRun sets a terminal run status.
func (s *Service) finishRun(run *model.PipelineRun, status model.RunStatus, failure *model.RunError) {
	now := s.now()
	run.Status, run.Error, run.FinishedAt = status, failure, &now
	s.logger.Info("pipeline run finished", "run_id", run.ID, "status", status)
}

// validateRequest enforces kind-specific criteria and evaluation-time rules.
func validateRequest(kind model.Kind, criteria *model.Criteria, evaluatedAt *time.Time, now time.Time) error {
	if !kind.IsValid() {
		return model.NewValidationError("kind", "must be INGEST, REPROCESS or EVALUATE")
	}
	if kind == model.KindEvaluate {
		if criteria != nil {
			return model.NewValidationError("criteria", "is only allowed for REPROCESS")
		}
		if evaluatedAt == nil {
			return model.NewValidationError("evaluated_at", "is required for EVALUATE")
		}
		if evaluatedAt.After(now) {
			return model.NewValidationError("evaluated_at", "must not be in the future")
		}
		return nil
	}
	if evaluatedAt != nil {
		return model.NewValidationError("evaluated_at", "is only allowed for EVALUATE")
	}
	if kind == model.KindIngest {
		if criteria != nil {
			return model.NewValidationError("criteria", "is only allowed for REPROCESS")
		}
		return nil
	}
	if criteria == nil {
		return model.NewValidationError("criteria", "is required for REPROCESS")
	}
	if !criteria.LastSeenFrom.Before(criteria.LastSeenUntil) {
		return model.NewValidationError("criteria.last_seen_from", "must be earlier than last_seen_until")
	}
	for _, source := range criteria.Sources {
		if !slices.Contains(model.Sources, source) {
			return model.NewValidationError("criteria.sources", "must contain only threads, tiktok, youtube or news")
		}
	}
	return nil
}

// criteriaInput converts stored criteria to the worker wire form.
func criteriaInput(criteria *model.Criteria) *model.CriteriaInput {
	if criteria == nil {
		return nil
	}
	return &model.CriteriaInput{Sources: criteria.Sources, LastSeenFrom: criteria.LastSeenFrom.UTC().Format(time.RFC3339Nano),
		LastSeenUntil: criteria.LastSeenUntil.UTC().Format(time.RFC3339Nano)}
}

// sealedFrom converts SEAL_INPUT output into stored sealed input.
func sealedFrom(output model.JobOutput) *model.Sealed {
	sealed := &model.Sealed{Offsets: append([]model.Offset{}, output.Offsets...), SourceLastSuccess: output.SourceLastSuccess}
	if output.EvaluatedAt != nil {
		if parsed, err := time.Parse(time.RFC3339Nano, *output.EvaluatedAt); err == nil {
			parsed = parsed.UTC()
			sealed.EvaluatedAt = &parsed
		}
	}
	if c := output.Criteria; c != nil {
		from, fromErr := time.Parse(time.RFC3339Nano, c.LastSeenFrom)
		until, untilErr := time.Parse(time.RFC3339Nano, c.LastSeenUntil)
		if fromErr == nil && untilErr == nil {
			sealed.Criteria = &model.Criteria{Sources: c.Sources, LastSeenFrom: from.UTC(), LastSeenUntil: until.UTC()}
		}
	}
	return sealed
}

// utcPointer normalizes an optional timestamp.
func utcPointer(value *time.Time) *time.Time {
	if value == nil {
		return nil
	}
	utc := value.UTC()
	return &utc
}

// cloneRun deep-copies the mutable slices so failed saves never leak partial changes.
func cloneRun(run model.PipelineRun) model.PipelineRun {
	clone := run
	clone.Steps = make([]model.Step, len(run.Steps))
	for i, step := range run.Steps {
		clone.Steps[i] = step
		clone.Steps[i].Attempts = append([]model.Attempt{}, step.Attempts...)
	}
	return clone
}

// isCanonicalUUID accepts canonical lowercase RFC 4122 UUIDs, optionally of one version.
func isCanonicalUUID(value string, version int) bool {
	id, err := uuid.Parse(value)
	return err == nil && id.Variant() == uuid.RFC4122 && id.String() == value && (version == 0 || int(id.Version()) == version)
}

// SetAPICache configures shared caching for the expensive counts; live job state remains uncached.
func (s *Service) SetAPICache(cache *apicache.Manager) { s.apiCache = cache }
