package archive

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"reflect"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/archivewire"
	"github.com/giakiet05/thesis/apps/server/internal/events"
	"github.com/google/uuid"
)

// Store is the persistence the service needs; Repository implements it.
type Store interface {
	CurrentSettings(ctx context.Context, defaults Settings, now time.Time) (Settings, error)
	UpdateSettings(ctx context.Context, expectedRevision int64, next Settings) error
	CreateRun(ctx context.Context, run Run) error
	SaveRun(ctx context.Context, run Run) error
	RequestCancel(ctx context.Context, id string, now time.Time) (Run, error)
	GetRun(ctx context.Context, id string) (Run, error)
	ListRuns(ctx context.Context, limit int64) ([]Run, error)
	ListActive(ctx context.Context) ([]Run, error)
	StorageSince(ctx context.Context, since time.Time) ([]archivewire.StorageStats, error)
}

// LatestLines reads the newest log line ID of a run, to announce new lines over SSE.
type LatestLines interface {
	LatestLineID(ctx context.Context, runID string) (string, error)
}

// Service owns the archive schedule, run lifecycle and archiver reconciliation.
type Service struct {
	store    Store
	archiver Archiver
	lines    LatestLines
	events   events.Publisher
	logger   *slog.Logger
	now      func() time.Time
	defaults Settings
	// unavailableTimeout is how long the archiver may stay unreachable before an active run fails.
	unavailableTimeout time.Duration
	// seenLines remembers the newest log line announced per active run (tracker goroutine only).
	seenLines map[string]string
}

// Options tune the service; zero values select defaults.
type Options struct {
	Defaults           *Settings
	UnavailableTimeout time.Duration
	Now                func() time.Time
}

// NewService wires the service.
//
// Errors: missing dependencies.
func NewService(store Store, archiver Archiver, lines LatestLines, publisher events.Publisher, logger *slog.Logger, options Options) (*Service, error) {
	if store == nil || archiver == nil || logger == nil {
		return nil, errors.New("archive store, archiver client and logger are required")
	}
	if publisher == nil {
		publisher = events.Nop{}
	}
	service := &Service{store: store, archiver: archiver, lines: lines, events: publisher, logger: logger, now: time.Now,
		defaults: DefaultSettings(), unavailableTimeout: 10 * time.Minute, seenLines: map[string]string{}}
	if options.Defaults != nil {
		service.defaults = *options.Defaults
	}
	if options.UnavailableTimeout > 0 {
		service.unavailableTimeout = options.UnavailableTimeout
	}
	if options.Now != nil {
		service.now = options.Now
	}
	return service, nil
}

// GetSettings returns the settings and, unless paused, the next scheduled run.
func (s *Service) GetSettings(ctx context.Context) (SettingsView, error) {
	current, err := s.store.CurrentSettings(ctx, s.defaults, s.now().UTC())
	if err != nil {
		return SettingsView{}, err
	}
	return s.view(current), nil
}

// UpdateSettings replaces the editable settings at expectedRevision; Paused is kept (use SetPaused).
//
// Errors: ValidationError, ErrRevisionConflict, database errors.
func (s *Service) UpdateSettings(ctx context.Context, expectedRevision int64, next Settings) (SettingsView, error) {
	current, err := s.store.CurrentSettings(ctx, s.defaults, s.now().UTC())
	if err != nil {
		return SettingsView{}, err
	}
	if current.Revision != expectedRevision {
		return SettingsView{}, ErrRevisionConflict
	}
	next.Paused, next.Revision, next.UpdatedAt = current.Paused, current.Revision, current.UpdatedAt
	if err := next.Validate(); err != nil {
		return SettingsView{}, err
	}
	if next == current {
		return s.view(current), nil
	}
	return s.saveSettings(ctx, current, next)
}

// SetPaused pauses or resumes the schedule; resuming never fires a slot that passed while paused.
//
// Errors: database errors.
func (s *Service) SetPaused(ctx context.Context, paused bool) (SettingsView, error) {
	current, err := s.store.CurrentSettings(ctx, s.defaults, s.now().UTC())
	if err != nil {
		return SettingsView{}, err
	}
	if current.Paused == paused {
		return s.view(current), nil
	}
	next := current
	next.Paused = paused
	return s.saveSettings(ctx, current, next)
}

// saveSettings stores next as the following revision and announces it.
func (s *Service) saveSettings(ctx context.Context, current, next Settings) (SettingsView, error) {
	next.Revision, next.UpdatedAt = current.Revision+1, s.now().UTC()
	if err := s.store.UpdateSettings(ctx, current.Revision, next); err != nil {
		return SettingsView{}, err
	}
	s.events.Publish(events.Event{Type: events.TypeArchiveSettings})
	s.logger.InfoContext(ctx, "archive settings updated", "revision", next.Revision, "paused", next.Paused, "daily_time", next.DailyTime,
		"timezone", next.Timezone, "retention_daily", next.RetentionDaily, "retention_weekly", next.RetentionWeekly,
		"media_hot_days", next.MediaHotDays, "cleanup_enabled", next.CleanupEnabled)
	return s.view(next), nil
}

// view adds the next due time to unpaused settings.
func (s *Service) view(current Settings) SettingsView {
	view := SettingsView{Settings: current}
	if current.Paused {
		return view
	}
	plan, err := current.Plan()
	if err != nil {
		return view
	}
	next := plan.Next(s.now())
	view.NextRunAt = &next
	return view
}

// StartRun creates a manual run of the chosen backup steps.
//
// Errors: ValidationError, ErrRunActive, database errors.
func (s *Service) StartRun(ctx context.Context, steps []archivewire.StepType) (Run, error) {
	ordered, err := ValidateBackupSteps(steps)
	if err != nil {
		return Run{}, err
	}
	settings, err := s.store.CurrentSettings(ctx, s.defaults, s.now().UTC())
	if err != nil {
		return Run{}, err
	}
	return s.create(ctx, TriggerManual, nil, ordered, settings, nil)
}

// StartRestore creates a restore run after checking the confirmation text.
//
// Errors: ErrConfirmation, ValidationError, ErrRunActive, database errors.
func (s *Service) StartRestore(ctx context.Context, request RestoreRequest) (Run, error) {
	steps, err := request.Steps()
	if err != nil {
		return Run{}, err
	}
	settings, err := s.store.CurrentSettings(ctx, s.defaults, s.now().UTC())
	if err != nil {
		return Run{}, err
	}
	params := &archivewire.RestoreParams{Backup: request.Backup, From: request.From, To: request.To}
	return s.create(ctx, TriggerRestore, nil, steps, settings, params)
}

// create stores a queued run; the tracker submits it on its next tick.
func (s *Service) create(ctx context.Context, trigger string, slot *time.Time, steps []archivewire.StepType, settings Settings, restore *archivewire.RestoreParams) (Run, error) {
	id, err := uuid.NewV7()
	if err != nil {
		return Run{}, fmt.Errorf("generate archive run id: %w", err)
	}
	now := s.now().UTC()
	run := Run{ID: id.String(), Trigger: trigger, ScheduledFor: slot, Steps: steps, Settings: settings.Wire(), Restore: restore,
		Status: StatusQueued, Lock: lockValue, CreatedAt: now, UpdatedAt: now}
	for _, step := range steps {
		run.StepStates = append(run.StepStates, archivewire.StepState{Type: step, Status: archivewire.StatusPending})
	}
	if err := run.Command().Validate(); err != nil {
		return Run{}, ValidationError{Field: "steps", Message: err.Error()}
	}
	if err := s.store.CreateRun(ctx, run); err != nil {
		return Run{}, err
	}
	s.announce(run)
	s.logger.InfoContext(ctx, "archive run created", "run_id", run.ID, "trigger", trigger, "steps", steps)
	return run, nil
}

// Cancel asks an active run to stop; a queued run stops at once, a running one before its next step.
//
// Errors: ErrRunNotFound, database errors.
func (s *Service) Cancel(ctx context.Context, id string) (Run, error) {
	run, err := s.store.RequestCancel(ctx, id, s.now().UTC())
	if err != nil {
		return Run{}, err
	}
	if run.Active() {
		s.announce(run)
		s.logger.InfoContext(ctx, "archive run cancel requested", "run_id", id)
	}
	return run, nil
}

// GetRun returns one run.
func (s *Service) GetRun(ctx context.Context, id string) (Run, error) { return s.store.GetRun(ctx, id) }

// ListRuns returns the newest runs.
func (s *Service) ListRuns(ctx context.Context, limit int64) ([]Run, error) {
	return s.store.ListRuns(ctx, limit)
}

// Backups lists the Mongo backups on the remote through the archiver.
func (s *Service) Backups(ctx context.Context) ([]archivewire.Backup, error) {
	return s.archiver.Backups(ctx)
}

// Storage returns the measurements of the last days.
func (s *Service) Storage(ctx context.Context, days int) (StorageView, error) {
	items, err := s.store.StorageSince(ctx, s.now().UTC().AddDate(0, 0, -days))
	if err != nil {
		return StorageView{}, err
	}
	return StorageView{Items: items}, nil
}

// RunSchedule creates the scheduled run of each due slot until ctx is cancelled.
func (s *Service) RunSchedule(ctx context.Context, interval time.Duration) {
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	for {
		s.ScheduleTick(ctx)
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}

// ScheduleTick creates a run for the latest daily slot when the schedule is active and the slot has none.
//
// A slot before the last settings change (including a resume) is never fired. While another run is
// active the slot waits; it stays the latest slot until the next day's anchor.
func (s *Service) ScheduleTick(ctx context.Context) {
	settings, err := s.store.CurrentSettings(ctx, s.defaults, s.now().UTC())
	if err != nil {
		s.logger.WarnContext(ctx, "read archive settings for schedule failed", "error", err)
		return
	}
	if settings.Paused {
		return
	}
	plan, err := settings.Plan()
	if err != nil {
		s.logger.ErrorContext(ctx, "archive schedule is invalid", "error", err)
		return
	}
	slot := plan.Latest(s.now())
	if slot.Before(settings.UpdatedAt) {
		return
	}
	_, err = s.create(ctx, TriggerSchedule, &slot, archivewire.BackupSteps, settings, nil)
	switch {
	case err == nil, errors.Is(err, ErrSlotTaken), errors.Is(err, ErrRunActive):
	default:
		s.logger.WarnContext(ctx, "create scheduled archive run failed", "slot", slot, "error", err)
	}
}

// RunTracker reconciles active runs with the archiver until ctx is cancelled.
func (s *Service) RunTracker(ctx context.Context, interval time.Duration) {
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	for {
		s.TrackTick(ctx)
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}

// TrackTick submits queued runs, delivers cancels, copies job progress and announces new log lines.
//
// After a server restart the stored runs simply resume here (submission is an idempotent replay);
// after an archiver restart the job is gone and its run fails with ARCHIVER_LOST_JOB, so no step repeats unseen.
func (s *Service) TrackTick(ctx context.Context) {
	active, err := s.store.ListActive(ctx)
	if err != nil {
		if ctx.Err() == nil {
			s.logger.WarnContext(ctx, "list active archive runs failed", "error", err)
		}
		return
	}
	seen := make(map[string]string, len(active))
	for _, run := range active {
		next := s.reconcile(ctx, run)
		if !reflect.DeepEqual(next, run) {
			next.UpdatedAt = s.now().UTC()
			if err := s.store.SaveRun(ctx, next); err != nil {
				s.logger.WarnContext(ctx, "save archive run failed", "run_id", run.ID, "error", err)
				continue
			}
			if next.Status != run.Status || !reflect.DeepEqual(next.StepStates, run.StepStates) {
				s.announce(next)
			}
			if !next.Active() {
				s.logger.InfoContext(ctx, "archive run finished", "run_id", next.ID, "status", next.Status)
			}
		}
		s.announceLines(ctx, run.ID, seen)
	}
	s.seenLines = seen
}

// reconcile returns the run updated from the archiver; it never writes.
func (s *Service) reconcile(ctx context.Context, run Run) Run {
	now := s.now().UTC()
	if run.Status == StatusQueued {
		if run.CancelRequested {
			return finish(run, StatusCancelled, nil, now)
		}
		job, err := s.archiver.Submit(ctx, run.Command())
		switch {
		case err == nil:
			run.LastContactAt = &now
			return apply(run, job, now)
		case errors.Is(err, ErrArchiverBusy):
			return run // another job (for example from before a server restart) is still running
		case errors.Is(err, ErrArchiverRejected):
			return finish(run, StatusFailed, &RunError{Code: ErrorArchiverRejected, Message: err.Error()}, now)
		default:
			return s.unreachable(ctx, run, run.CreatedAt, err, now)
		}
	}
	if run.CancelRequested && !run.CancelDelivered {
		if _, err := s.archiver.Cancel(ctx, run.ID); err == nil {
			run.CancelDelivered = true
		} else if !errors.Is(err, ErrJobNotFound) {
			s.logger.WarnContext(ctx, "deliver archive cancel failed", "run_id", run.ID, "error", err)
		}
	}
	job, err := s.archiver.Get(ctx, run.ID)
	switch {
	case err == nil:
		run.LastContactAt = &now
		return apply(run, job, now)
	case errors.Is(err, ErrJobNotFound):
		return finish(run, StatusFailed, &RunError{Code: ErrorArchiverLost, Message: "the archiver restarted during the run and lost the job; start a new run"}, now)
	default:
		since := run.CreatedAt
		if run.LastContactAt != nil {
			since = *run.LastContactAt
		}
		return s.unreachable(ctx, run, since, err, now)
	}
}

// unreachable fails the run once the archiver has been silent for longer than the timeout.
func (s *Service) unreachable(ctx context.Context, run Run, since time.Time, err error, now time.Time) Run {
	if now.Sub(since) < s.unavailableTimeout {
		s.logger.DebugContext(ctx, "archiver unreachable, will retry", "run_id", run.ID, "error", err)
		return run
	}
	return finish(run, StatusFailed, &RunError{Code: ErrorArchiverUnavailable,
		Message: fmt.Sprintf("the archiver did not answer for %s", s.unavailableTimeout)}, now)
}

// apply copies the archiver's job state into the run.
func apply(run Run, job archivewire.Job, now time.Time) Run {
	run.StepStates = job.Steps
	if run.StartedAt == nil {
		started := now
		if job.StartedAt != nil {
			started = *job.StartedAt
		}
		run.StartedAt = &started
	}
	if archivewire.Terminal(job.Status) {
		finished := now
		if job.FinishedAt != nil {
			finished = *job.FinishedAt
		}
		run.Status, run.FinishedAt, run.Lock = job.Status, &finished, ""
		return run
	}
	run.Status = StatusRunning
	return run
}

// finish ends a run with a status and optional error, releasing the lock.
func finish(run Run, status string, failure *RunError, now time.Time) Run {
	run.Status, run.Error, run.FinishedAt, run.Lock = status, failure, &now, ""
	for index := range run.StepStates {
		switch run.StepStates[index].Status {
		case archivewire.StatusRunning:
			// The step was interrupted with the job: it did not complete.
			run.StepStates[index].Status = archivewire.StatusFailed
		case archivewire.StatusPending:
			run.StepStates[index].Status = archivewire.StatusCancelled
		}
	}
	return run
}

// announceLines publishes `run.log` when a run's newest log line changed since the last tick.
func (s *Service) announceLines(ctx context.Context, runID string, seen map[string]string) {
	if s.lines == nil {
		return
	}
	latest, err := s.lines.LatestLineID(ctx, runID)
	if err != nil {
		s.logger.WarnContext(ctx, "read latest archive log line failed", "run_id", runID, "error", err)
		return
	}
	seen[runID] = latest
	if latest != "" && latest != s.seenLines[runID] {
		s.events.Publish(events.Event{Type: events.TypeRunLog, ID: runID, Source: "archive"})
	}
}

// announce publishes a run change.
func (s *Service) announce(run Run) {
	s.events.Publish(events.Event{Type: events.TypeArchiveRun, ID: run.ID, Status: run.Status})
}
