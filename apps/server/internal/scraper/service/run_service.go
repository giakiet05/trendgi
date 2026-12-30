package service

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/runlogs"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/google/uuid"
)

// RunRepository persists commands and compare-and-swap progress updates.
type RunRepository interface {
	FindByID(context.Context, string) (model.ScraperRun, error)
	FindByCommandID(context.Context, string) (model.ScraperRun, error)
	Create(context.Context, model.ScraperRun) (model.ScraperRun, bool, error)
	SaveProgress(context.Context, model.ScraperRun) (model.ScraperRun, error)
	ListActive(context.Context) ([]model.ScraperRun, error)
	List(context.Context, model.RunListOptions) (model.RunPage, error)
	ListDays(context.Context, model.RunListOptions) (model.RunDayPage, error)
}

// RunConfigRepository supplies the current source configuration.
type RunConfigRepository interface {
	FindBySource(context.Context, model.Source) (model.ScraperConfig, error)
}

// RunSeedRepository selects every active seed without API pagination.
type RunSeedRepository interface {
	FindActive(context.Context, model.Source) ([]model.SeedChannel, error)
}

// RunKeywordRepository selects every active keyword without API pagination.
type RunKeywordRepository interface {
	FindActive(context.Context, model.Source) ([]model.ScraperKeyword, error)
}

// PollClient controls private scrapers without accessing their content stream.
type PollClient interface {
	Submit(context.Context, model.Source, string, model.PollInput) (model.PollSnapshot, error)
	Get(context.Context, model.Source, string) (model.PollSnapshot, error)
}

// PollController sends ordered intent separately from immutable poll submission.
type PollController interface {
	Control(context.Context, model.Source, string, string, int64) (model.PollSnapshot, error)
}

// PollLogReader reads a poll's captured log lines after a sequence number (ADR-0021).
type PollLogReader interface {
	Logs(context.Context, model.Source, string, int64) ([]runlogs.ScraperLine, error)
}

// RunLogStore keeps pulled scraper log lines under the server run ID.
type RunLogStore interface {
	LastScraperSeq(context.Context, string) (int64, error)
	AppendScraper(context.Context, string, []runlogs.ScraperLine) error
}

// RunControlRepository persists control intent atomically before any network write.
type RunControlRepository interface {
	RequestControl(context.Context, string, int64, string, time.Time) (model.ScraperRun, error)
}

// RunDependencies supplies the durable store, target readers, and scraper client.
type RunDependencies struct {
	Runs     RunRepository
	Configs  RunConfigRepository
	Seeds    RunSeedRepository
	Keywords RunKeywordRepository
	Client   PollClient
	Logger   *slog.Logger
	// Logs stores scraper log lines; nil (or a client without PollLogReader) disables pulling.
	Logs RunLogStore
}

// RunOptions controls reconciliation frequency and loss-of-contact tolerance.
type RunOptions struct {
	PollInterval       time.Duration
	UnavailableTimeout time.Duration
}

// RunService creates immutable commands and reconciles active execution metadata.
type RunService struct {
	deps    RunDependencies
	options RunOptions
	now     func() time.Time
}

// NewRunService validates dependencies and timing; it starts no goroutines.
func NewRunService(deps RunDependencies, options RunOptions) (*RunService, error) {
	if deps.Runs == nil || deps.Configs == nil || deps.Seeds == nil || deps.Keywords == nil || deps.Client == nil || deps.Logger == nil {
		return nil, errors.New("run dependencies are required")
	}
	if options.PollInterval <= 0 || options.UnavailableTimeout <= 0 {
		return nil, errors.New("run timing must be positive")
	}
	return &RunService{deps: deps, options: options, now: time.Now}, nil
}

// CreateManual freezes active targets before dispatch. Replays return the original
// source-owned run even if configuration or targets have subsequently changed.
func (s *RunService) CreateManual(ctx context.Context, source model.Source, commandID string, scope model.RunTargetScope) (model.ScraperRun, bool, error) {
	return s.create(ctx, source, commandID, scope, model.TriggerManual, nil)
}

// CreateScheduled starts the run of one schedule slot under a fresh command ID.
//
// Parameters:
//   - source: scraper to run.
//   - slot: due time of the schedule slot, stored as `scheduled_for`.
//   - scope: target groups to poll, from the schedule; empty means ALL.
//
// Returns the run and whether it was created, or the same errors as CreateManual
// (ErrScraperRunAlreadyActive when another run of the source is unfinished).
func (s *RunService) CreateScheduled(ctx context.Context, source model.Source, slot time.Time, scope model.RunTargetScope) (model.ScraperRun, bool, error) {
	commandID, err := uuid.NewV7()
	if err != nil {
		return model.ScraperRun{}, false, fmt.Errorf("generate scheduled command ID: %w", err)
	}
	slot = slot.UTC()
	return s.create(ctx, source, commandID.String(), scope.Effective(), model.TriggerScheduled, &slot)
}

// create validates, freezes targets and dispatches a run with the given origin.
func (s *RunService) create(ctx context.Context, source model.Source, commandID string, scope model.RunTargetScope,
	trigger model.RunTrigger, scheduledFor *time.Time) (model.ScraperRun, bool, error) {
	if !source.IsValid() {
		return model.ScraperRun{}, false, model.ErrScraperNotFound
	}
	if !isCanonicalV7(commandID) {
		return model.ScraperRun{}, false, model.ErrInvalidCommandID
	}
	if scope != model.RunTargetsAll && scope != model.RunTargetsSeeds && scope != model.RunTargetsKeywords {
		return model.ScraperRun{}, false, model.NewValidationError("target_scope", "must be ALL, SEEDS, or KEYWORDS")
	}
	existing, err := s.deps.Runs.FindByCommandID(ctx, commandID)
	if err == nil {
		if existing.Source != source || existing.TargetScope.Effective() != scope {
			return model.ScraperRun{}, false, model.ErrIdempotencyKeyReused
		}
		return existing, false, nil
	}
	if !errors.Is(err, model.ErrScraperRunNotFound) {
		return model.ScraperRun{}, false, err
	}
	if source == model.SourceNews && scope == model.RunTargetsKeywords {
		return model.ScraperRun{}, false, model.ErrSourceCapabilityUnsupported
	}
	cfg, err := s.deps.Configs.FindBySource(ctx, source)
	if err != nil {
		return model.ScraperRun{}, false, err
	}
	if !cfg.IsEnabled {
		return model.ScraperRun{}, false, model.ErrScraperDisabled
	}
	input := model.PollInput{Options: effectiveOptions(ctx, s.deps.Client, source, cfg.RuntimeOverrides), Targets: make([]model.PollTarget, 0)}
	if scope != model.RunTargetsKeywords {
		seeds, err := s.deps.Seeds.FindActive(ctx, source)
		if err != nil {
			return model.ScraperRun{}, false, err
		}
		for _, seed := range seeds {
			input.Targets = append(input.Targets, model.PollTarget{Kind: "SEED", TargetKey: seed.TargetKey, DisplayName: seed.DisplayName, ChannelConfig: seed.ChannelConfig})
		}
	}
	if source != model.SourceNews && scope != model.RunTargetsSeeds {
		keywords, err := s.deps.Keywords.FindActive(ctx, source)
		if err != nil {
			return model.ScraperRun{}, false, err
		}
		for _, keyword := range keywords {
			input.Targets = append(input.Targets, model.PollTarget{Kind: "KEYWORD", Query: keyword.Query})
		}
	}
	if len(input.Targets) == 0 {
		return model.ScraperRun{}, false, model.ErrNoActiveTargets
	}
	return s.start(ctx, model.ScraperRun{CommandID: commandID, Source: source, Trigger: trigger, ScheduledFor: scheduledFor,
		TargetScope: scope, ConfigRevision: cfg.Revision, Input: input})
}

// CreateQueued starts one crawl-queue batch with exactly the given targets.
//
// Parameters:
//   - source: scraper to run.
//   - targets: seeds and keywords chosen by the queue.
//   - tune: adjusts the effective runtime options of this batch only; nil keeps them.
//
// Returns the created run, or the same errors as CreateManual (ErrScraperRunAlreadyActive when the
// source is busy).
func (s *RunService) CreateQueued(ctx context.Context, source model.Source, targets []model.PollTarget, tune func(*model.RuntimeOverrides)) (model.ScraperRun, error) {
	if len(targets) == 0 {
		return model.ScraperRun{}, model.ErrNoActiveTargets
	}
	cfg, err := s.deps.Configs.FindBySource(ctx, source)
	if err != nil {
		return model.ScraperRun{}, err
	}
	if !cfg.IsEnabled {
		return model.ScraperRun{}, model.ErrScraperDisabled
	}
	commandID, err := uuid.NewV7()
	if err != nil {
		return model.ScraperRun{}, fmt.Errorf("generate queued command ID: %w", err)
	}
	var options model.RuntimeOverrides
	if effective := effectiveOptions(ctx, s.deps.Client, source, cfg.RuntimeOverrides); effective != nil {
		options = *effective
	}
	if tune != nil {
		tune(&options)
	}
	run, _, err := s.start(ctx, model.ScraperRun{CommandID: commandID.String(), Source: source, Trigger: model.TriggerScheduled,
		TargetScope: model.RunTargetsAll, ConfigRevision: cfg.Revision, Queued: true, Input: model.PollInput{Targets: targets, Options: &options}})
	return run, err
}

// start stores a run with frozen input and dispatches it unless the command was already stored.
func (s *RunService) start(ctx context.Context, draft model.ScraperRun) (model.ScraperRun, bool, error) {
	id, err := uuid.NewV7()
	if err != nil {
		return model.ScraperRun{}, false, fmt.Errorf("generate scraper run ID: %w", err)
	}
	now := s.now().UTC().Truncate(time.Millisecond)
	draft.ID, draft.Status, draft.RequestedAt, draft.UpdatedAt, draft.Revision = id.String(), model.RunQueued, now, now, 1
	draft.Counts = model.RunCounts{TargetsRequested: int64(len(draft.Input.Targets))}
	run, created, err := s.deps.Runs.Create(ctx, draft)
	if err != nil {
		return model.ScraperRun{}, false, err
	}
	if run.Source != draft.Source || run.TargetScope.Effective() != draft.TargetScope {
		return model.ScraperRun{}, false, model.ErrIdempotencyKeyReused
	}
	if !created {
		return run, false, nil
	}
	run, err = s.dispatch(ctx, run)
	return run, true, err
}

// ControlRun persists a revision-checked action and attempts delivery; the tracker
// retries lost responses after restart. Source enablement does not affect existing runs.
func (s *RunService) ControlRun(ctx context.Context, id, action string, expected int64) (model.ScraperRun, error) {
	if !isCanonicalV7(id) {
		return model.ScraperRun{}, model.ErrInvalidRunID
	}
	if expected < 0 {
		return model.ScraperRun{}, model.NewValidationError("expected_control_revision", "must be non-negative")
	}
	repository, ok := s.deps.Runs.(RunControlRepository)
	if !ok {
		return model.ScraperRun{}, errors.New("run control repository is unavailable")
	}
	run, err := repository.RequestControl(ctx, id, expected, action, s.now().UTC().Truncate(time.Millisecond))
	if err != nil || !run.Status.IsActive() {
		return run, err
	}
	return s.reconcile(ctx, run)
}

// GetRun returns a run and refreshes active progress; temporary scraper outages
// keep its last confirmed state while persistence failures are returned.
func (s *RunService) GetRun(ctx context.Context, id string) (model.ScraperRun, error) {
	if !isCanonicalV7(id) {
		return model.ScraperRun{}, model.ErrInvalidRunID
	}
	run, err := s.deps.Runs.FindByID(ctx, id)
	if err != nil || !run.Status.IsActive() {
		return run, err
	}
	return s.reconcile(ctx, run)
}

// ListRuns validates filters and returns persisted execution history.
func (s *RunService) ListRuns(ctx context.Context, options model.RunListOptions) (model.RunPage, error) {
	if err := model.ValidateRunListOptions(options); err != nil {
		return model.RunPage{}, err
	}
	return s.deps.Runs.List(ctx, options)
}

// ListRunDays validates filters and returns the history summed by local calendar day and source.
func (s *RunService) ListRunDays(ctx context.Context, options model.RunListOptions) (model.RunDayPage, error) {
	if err := model.ValidateRunListOptions(options); err != nil {
		return model.RunDayPage{}, err
	}
	return s.deps.Runs.ListDays(ctx, options)
}

// Run reconciles persisted active runs immediately and on each tick until ctx
// is canceled. Restart recovery uses the same frozen commands and command IDs.
func (s *RunService) Run(ctx context.Context) {
	ticker := time.NewTicker(s.options.PollInterval)
	defer ticker.Stop()
	for {
		runs, err := s.deps.Runs.ListActive(ctx)
		if err != nil && ctx.Err() == nil {
			s.deps.Logger.ErrorContext(ctx, "list active scraper runs failed", "error", err)
		}
		for _, run := range runs {
			if ctx.Err() != nil {
				return
			}
			if _, err := s.reconcile(ctx, run); err != nil && ctx.Err() == nil {
				s.deps.Logger.WarnContext(ctx, "reconcile scraper run failed", "run_id", run.ID, "source", run.Source, "error", err)
			}
		}
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}

// dispatch retries an unconfirmed request once with the identical durable payload.
// Confirmed rejections fail the run; ambiguous acceptance is recorded as UNKNOWN.
func (s *RunService) dispatch(ctx context.Context, run model.ScraperRun) (model.ScraperRun, error) {
	var snapshot model.PollSnapshot
	var err error
	for attempt := 0; attempt < 2; attempt++ {
		snapshot, err = s.deps.Client.Submit(ctx, run.Source, run.CommandID, run.Input)
		if err == nil && !snapshotMatchesRun(run, snapshot) {
			err = model.ErrScraperUnavailable
		}
		var rejection *model.PollRejection
		if err == nil || errors.As(err, &rejection) || ctx.Err() != nil {
			break
		}
	}
	if err == nil {
		return s.apply(ctx, run, snapshot)
	}
	if ctx.Err() != nil {
		return run, ctx.Err()
	}
	var rejection *model.PollRejection
	if errors.As(err, &rejection) {
		run.Status = model.RunFailed
		run.Error = &model.RunError{Code: rejection.Code, Message: "The scraper rejected the command."}
	} else {
		run.Status = model.RunUnknown
		run.Error = &model.RunError{Code: "ACCEPTANCE_UNKNOWN", Message: "Could not confirm whether the scraper accepted the run (connection interrupted)."}
	}
	now := s.now().UTC().Truncate(time.Millisecond)
	run.FinishedAt, run.UpdatedAt = &now, now
	saved, saveErr := s.deps.Runs.SaveProgress(ctx, run)
	if saveErr != nil {
		return run, saveErr
	}
	if rejection != nil && rejection.Code == "SCRAPER_BUSY" {
		return saved, model.ErrScraperRunAlreadyActive
	}
	if rejection != nil && rejection.Code == "COMMAND_ID_REUSED" {
		return saved, model.ErrIdempotencyKeyReused
	}
	return saved, model.ErrScraperUnavailable
}

// reconcile retrieves a known poll or safely resubmits a command left queued.
func (s *RunService) reconcile(ctx context.Context, run model.ScraperRun) (model.ScraperRun, error) {
	if run.ScraperPollID == nil {
		saved, err := s.dispatch(ctx, run)
		// Detail reads still return metadata for a durably classified rejection or
		// uncertain outcome; only a persistence/cancellation failure prevents reading.
		if errors.Is(err, model.ErrScraperUnavailable) || errors.Is(err, model.ErrScraperRunAlreadyActive) || errors.Is(err, model.ErrIdempotencyKeyReused) {
			return saved, nil
		}
		return saved, err
	}
	var snapshot model.PollSnapshot
	var err error
	if run.ControlRevision > run.AcknowledgedControlRevision {
		controller, ok := s.deps.Client.(PollController)
		if !ok {
			return run, errors.New("poll control client is unavailable")
		}
		snapshot, err = controller.Control(ctx, run.Source, *run.ScraperPollID, run.ControlAction, run.ControlRevision)
		if errors.Is(err, model.ErrControlConflict) {
			// Completion may win the race with control; retrieve the real outcome.
			snapshot, err = s.deps.Client.Get(ctx, run.Source, *run.ScraperPollID)
		}
	} else {
		snapshot, err = s.deps.Client.Get(ctx, run.Source, *run.ScraperPollID)
	}
	if err == nil && !snapshotMatchesRun(run, snapshot) {
		err = model.ErrScraperUnavailable
	}
	if err == nil {
		s.pullLogs(ctx, run)
		return s.apply(ctx, run, snapshot)
	}
	if ctx.Err() != nil {
		return run, ctx.Err()
	}
	if errors.Is(err, model.ErrPollNotFound) || s.contactExpired(run) {
		now := s.now().UTC().Truncate(time.Millisecond)
		run.Status, run.FinishedAt, run.UpdatedAt = model.RunUnknown, &now, now
		if errors.Is(err, model.ErrPollNotFound) {
			run.Error = &model.RunError{Code: "POLL_LOST", Message: "The scraper restarted while running; poll state was lost."}
		} else {
			run.Error = &model.RunError{Code: "POLL_UNAVAILABLE", Message: "The scraper stopped responding before the poll finished."}
		}
		return s.deps.Runs.SaveProgress(ctx, run)
	}
	s.deps.Logger.WarnContext(ctx, "scraper poll temporarily unavailable", "run_id", run.ID, "source", run.Source, "error", err)
	return run, nil
}

// contactExpired bounds ambiguous contact loss by both the last snapshot and the
// immutable execution budget. A transient outage must not finalize a poll that
// can still be collecting; missing or invalid legacy budgets retain the old grace.
// It returns true only after both deadlines, without changing scraper timeouts.
func (s *RunService) contactExpired(run model.ScraperRun) bool {
	until := run.UpdatedAt.Add(s.options.UnavailableTimeout)
	if options := run.Input.Options; options != nil && options.PollTimeoutSeconds != nil {
		seconds := *options.PollTimeoutSeconds
		// Guard conversion to Duration; invalid legacy values retain the contact grace.
		if seconds > 0 && seconds < float64(1<<63-1)/float64(time.Second) {
			started := run.RequestedAt
			if run.StartedAt != nil {
				started = *run.StartedAt
			}
			executionUntil := started.Add(time.Duration(seconds * float64(time.Second))).Add(s.options.UnavailableTimeout)
			if run.PausedDurationMs > 0 {
				executionUntil = executionUntil.Add(time.Duration(run.PausedDurationMs) * time.Millisecond)
			}
			if run.PausedAt != nil {
				if currentPause := s.now().Sub(*run.PausedAt); currentPause > 0 {
					executionUntil = executionUntil.Add(currentPause)
				}
			}
			if executionUntil.After(until) {
				until = executionUntil
			}
		}
	}
	return !s.now().Before(until)
}

// apply updates mutable execution fields after the snapshot identity is verified.
func (s *RunService) apply(ctx context.Context, run model.ScraperRun, snapshot model.PollSnapshot) (model.ScraperRun, error) {
	if !run.Status.IsActive() || snapshot.SnapshotRevision < run.SnapshotRevision {
		return run, nil
	}
	if snapshot.ControlRevision > run.ControlRevision {
		return run, model.ErrScraperUnavailable
	}
	run.SnapshotRevision = snapshot.SnapshotRevision
	run.AcknowledgedControlRevision = snapshot.ControlRevision
	run.ScraperPollID = &snapshot.PollID
	// Poll snapshots may arrive out of order from concurrent GET and tracker calls.
	if run.Status == model.RunRunning && snapshot.State == model.RunQueued {
		return run, nil
	}
	run.Status, run.StartedAt, run.FinishedAt = snapshot.State, snapshot.StartedAt, snapshot.FinishedAt
	if snapshot.State.IsActive() && snapshot.ControlRevision < run.ControlRevision {
		pending, transitionErr := model.ControlTransition(model.RunRunning, run.ControlAction)
		if run.ControlAction == "resume" {
			pending = model.RunResumeRequested
			transitionErr = nil
		}
		if transitionErr == nil {
			run.Status = pending
		}
	}
	now := s.now().UTC().Truncate(time.Millisecond)
	run.UpdatedAt = now
	if run.Status == model.RunPaused {
		if run.PausedAt == nil {
			pausedAt := now
			run.PausedAt = &pausedAt
		}
	} else if run.PausedAt != nil {
		if delta := now.Sub(*run.PausedAt).Milliseconds(); delta > 0 {
			run.PausedDurationMs += delta
		}
		run.PausedAt = nil
	}
	if snapshot.Progress != nil && snapshot.Result == nil && progressAdvances(run.Counts, *snapshot.Progress) {
		run.Counts.ItemsPublished = snapshot.Progress.ItemsPublished
		run.Counts.MediaCounts = snapshot.Progress.MediaCounts
	}
	if snapshot.Result != nil {
		run.Counts, run.HealthStatus = snapshot.Result.RunCounts, &snapshot.Result.HealthStatus
		run.TargetResults = snapshot.Result.Targets
	}
	if snapshot.Error != nil {
		run.Error = &model.RunError{Code: "SCRAPER_EXECUTION_FAILED", Message: "The scraper could not finish the poll."}
		if snapshot.Error.Code == "PUBLISH_FAILED" {
			run.Error = &model.RunError{Code: "PUBLISH_FAILED", Message: "Kafka could not confirm all poll items."}
		}
	}
	return s.deps.Runs.SaveProgress(ctx, run)
}

// progressAdvances keeps out-of-order live snapshots from regressing confirmed counts.
func progressAdvances(current model.RunCounts, next model.PollProgress) bool {
	if next.ItemsPublished < current.ItemsPublished {
		return false
	}
	oldValues := []*int64{current.MediaDiscovered, current.MediaStored, current.MediaFailed, current.MediaBytesStored, current.ItemsMediaIncomplete}
	newValues := []*int64{next.MediaDiscovered, next.MediaStored, next.MediaFailed, next.MediaBytesStored, next.ItemsMediaIncomplete}
	for i, value := range oldValues {
		if value != nil && (newValues[i] == nil || *newValues[i] < *value) {
			return false
		}
	}
	return true
}

// snapshotMatchesRun rejects cross-command responses and inconsistent target totals.
func snapshotMatchesRun(run model.ScraperRun, snapshot model.PollSnapshot) bool {
	return snapshot.CommandID == run.CommandID && snapshot.Source == run.Source &&
		(run.ScraperPollID == nil || *run.ScraperPollID == snapshot.PollID) &&
		(snapshot.Result == nil || snapshot.Result.TargetsRequested == int64(len(run.Input.Targets)))
}

// isCanonicalV7 rejects noncanonical UUID spellings and other UUID versions.
func isCanonicalV7(value string) bool {
	id, err := uuid.Parse(value)
	return err == nil && id.Version() == 7 && id.Variant() == uuid.RFC4122 && id.String() == value
}

// maxLogPagesPerReconcile bounds how much one reconcile pass copies, so a noisy poll cannot stall the tracker.
const maxLogPagesPerReconcile = 5

// pullLogs copies new log lines of the run's poll into the run log store.
//
// It runs before the snapshot is applied, so the final pass of a finished poll still
// copies its last lines. Failures are logged and retried on the next pass; they never
// change the run outcome.
func (s *RunService) pullLogs(ctx context.Context, run model.ScraperRun) {
	reader, ok := s.deps.Client.(PollLogReader)
	if !ok || s.deps.Logs == nil || run.ScraperPollID == nil {
		return
	}
	after, err := s.deps.Logs.LastScraperSeq(ctx, run.ID)
	for page := 0; err == nil && page < maxLogPagesPerReconcile; page++ {
		var lines []runlogs.ScraperLine
		lines, err = reader.Logs(ctx, run.Source, *run.ScraperPollID, after)
		if err != nil || len(lines) == 0 {
			break
		}
		if err = s.deps.Logs.AppendScraper(ctx, run.ID, lines); err != nil {
			break
		}
		after = lines[len(lines)-1].Seq
	}
	if err != nil && ctx.Err() == nil {
		s.deps.Logger.WarnContext(ctx, "pull scraper run logs failed", "run_id", run.ID, "source", run.Source, "error", err)
	}
}
