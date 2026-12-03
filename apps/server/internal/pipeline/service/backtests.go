package service

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// Backtest series controls.
const (
	// BacktestPause lets the current run finish and starts no new one.
	BacktestPause = "pause"
	// BacktestResume starts runs again.
	BacktestResume = "resume"
	// BacktestCancel stops the series and cancels its active run.
	BacktestCancel = "cancel"
	// BacktestRetry retries the run a FAILED series stopped at and then continues the series (v0.6).
	BacktestRetry = "retry"
)

// BacktestStore persists backtest series (ADR-0020).
type BacktestStore interface {
	Create(context.Context, model.BacktestSeries) error
	FindByID(context.Context, string) (model.BacktestSeries, error)
	List(context.Context) ([]model.BacktestSeries, error)
	ListOpen(context.Context) ([]model.BacktestSeries, error)
	Save(context.Context, model.BacktestSeries) (model.BacktestSeries, error)
}

// errBacktestsNotConfigured is returned when the service was built without a backtest store.
var errBacktestsNotConfigured = errors.New("backtest store is not configured")

// CreateBacktest stores a series that evaluates from, from+step, ..., up to to in its own topic namespace.
// The tracker then creates its EVALUATE runs one at a time.
//
// Parameters:
//   - name: series name and topic namespace (see model.ValidateBacktest).
//   - from, to: first and last evaluation time.
//   - stepHours: hours between evaluations.
//   - overrides: flat config keys applied to every run of the series (e.g. `embedding_profile`); nil for none.
//
// Returns the stored series; ErrProcessingNotConfigured, a ValidationError (including an invalid override),
// ErrBacktestNameTaken or database errors.
func (s *Service) CreateBacktest(ctx context.Context, name string, from, to time.Time, stepHours int64, overrides map[string]any) (model.BacktestSeries, error) {
	if s.options.Backtests == nil {
		return model.BacktestSeries{}, errBacktestsNotConfigured
	}
	if s.options.Processing == nil {
		return model.BacktestSeries{}, model.ErrProcessingNotConfigured
	}
	name = strings.TrimSpace(name)
	from, to = from.UTC(), to.UTC()
	now := s.now()
	if err := model.ValidateBacktest(name, from, to, stepHours, now); err != nil {
		return model.BacktestSeries{}, err
	}
	overrides = model.NormalizeConfigValues(overrides)
	parameters, revision, applied, err := s.backtestSnapshot(ctx, overrides)
	if err != nil {
		return model.BacktestSeries{}, err
	}
	series := model.BacktestSeries{ID: s.newID(), Name: name, From: from, To: to, StepHours: stepHours, Status: model.BacktestRunning,
		NextAt: &from, RunIDs: []string{}, ParameterOverrides: overrides, Parameters: parameters, ConfigRevision: revision,
		Overrides: applied, CreatedAt: now, UpdatedAt: now, Revision: 1}
	if err := s.options.Backtests.Create(ctx, series); err != nil {
		return model.BacktestSeries{}, err
	}
	s.logger.InfoContext(ctx, "backtest series created", "series_id", series.ID, "name", name, "runs", series.Total(),
		"overrides", overrides)
	return series, nil
}

// backtestSnapshot copies the current configuration and applies overrides once, returning its revision and differences.
// Invalid overrides, encoding failures and configuration-store errors are returned before a series is created.
func (s *Service) backtestSnapshot(ctx context.Context, overrides map[string]any) (*model.ProcessingParameters, int64, []model.ConfigChange, error) {
	current, revision, err := s.currentSnapshot(ctx)
	if err != nil {
		return nil, 0, nil, err
	}
	if current == nil {
		return nil, 0, nil, model.ErrProcessingNotConfigured
	}
	parameters, err := model.CloneProcessingParameters(*current)
	if err != nil {
		return nil, 0, nil, err
	}
	if parameters.AnalysisMode == "" {
		parameters.AnalysisMode = "full"
	}
	if parameters.DiscoveryScope == "" {
		parameters.DiscoveryScope = "all"
	}
	var applied []model.ConfigChange
	if len(overrides) > 0 {
		parameters, applied, err = model.ApplyConfigChanges(parameters, overrides)
		if err != nil {
			return nil, 0, nil, err
		}
	}
	return &parameters, revision, applied, nil
}

// ListBacktests returns the most recent series, newest first.
func (s *Service) ListBacktests(ctx context.Context) ([]model.BacktestSeries, error) {
	if s.options.Backtests == nil {
		return []model.BacktestSeries{}, nil
	}
	return s.options.Backtests.List(ctx)
}

// GetBacktest returns one series; ErrBacktestNotFound when it does not exist.
func (s *Service) GetBacktest(ctx context.Context, id string) (model.BacktestSeries, error) {
	if s.options.Backtests == nil {
		return model.BacktestSeries{}, model.ErrBacktestNotFound
	}
	return s.options.Backtests.FindByID(ctx, id)
}

// ControlBacktest pauses, resumes or cancels a series; cancelling also cancels its active run.
//
// Returns the updated series; ErrBacktestControlConflict when the action does not apply to its status.
func (s *Service) ControlBacktest(ctx context.Context, id, action string) (model.BacktestSeries, error) {
	series, err := s.GetBacktest(ctx, id)
	if err != nil {
		return series, err
	}
	now := s.now()
	switch {
	case action == BacktestPause && series.Status == model.BacktestRunning:
		series.Status = model.BacktestPaused
	case action == BacktestResume && series.Status == model.BacktestPaused:
		series.Status = model.BacktestRunning
	case action == BacktestRetry && series.Status == model.BacktestFailed && len(series.RunIDs) > 0:
		// The series stopped at its newest run; retrying it keeps the namespace, so trend lifecycles go on unbroken.
		runID := series.RunIDs[len(series.RunIDs)-1]
		run, err := s.runs.FindByID(ctx, runID)
		if err != nil {
			return series, err
		}
		retried, err := s.Control(ctx, runID, model.ActionRetry, run.ControlRevision)
		if err != nil {
			return series, err
		}
		at := retried.EvaluatedAt
		if at == nil && retried.Sealed != nil {
			at = retried.Sealed.EvaluatedAt
		}
		series.Status, series.ActiveRunID, series.NextAt, series.FinishedAt, series.Error = model.BacktestRunning, runID, at, nil, ""
	case action == BacktestCancel && series.IsOpen():
		if series.ActiveRunID != "" {
			if err := s.cancelRun(ctx, series.ActiveRunID); err != nil {
				return series, err
			}
		}
		series.Status, series.ActiveRunID, series.NextAt, series.FinishedAt = model.BacktestCancelled, "", nil, &now
	case action != BacktestPause && action != BacktestResume && action != BacktestCancel && action != BacktestRetry:
		return series, model.NewValidationError("action", "must be pause, resume, cancel or retry")
	default:
		return series, model.ErrBacktestControlConflict
	}
	series.UpdatedAt = now
	saved, err := s.options.Backtests.Save(ctx, series)
	if err == nil {
		s.logger.InfoContext(ctx, "backtest series control", "series_id", id, "action", action, "status", saved.Status)
	}
	return saved, err
}

// cancelRun requests cancellation of a run that is still active.
func (s *Service) cancelRun(ctx context.Context, runID string) error {
	run, err := s.runs.FindByID(ctx, runID)
	if err != nil {
		return err
	}
	if !run.Status.IsActive() {
		return nil
	}
	_, err = s.Control(ctx, run.ID, model.ActionCancel, run.ControlRevision)
	return err
}

// advanceBacktests settles finished series runs and starts at most one new run per pass.
//
// Only one pipeline run is active at a time, so a series waits while any run (a scheduled INGEST, another
// series) is active. A completed run moves the series to its next time; any other end fails the series.
func (s *Service) advanceBacktests(ctx context.Context) error {
	if s.options.Backtests == nil {
		return nil
	}
	open, err := s.options.Backtests.ListOpen(ctx)
	if err != nil {
		return err
	}
	for _, series := range open {
		if series.ActiveRunID != "" {
			settled, done, err := s.settleBacktestRun(ctx, series)
			if err != nil || !done {
				return err
			}
			series = settled
		}
		if series.Status != model.BacktestRunning || series.NextAt == nil {
			continue
		}
		return s.startBacktestRun(ctx, series)
	}
	return nil
}

// settleBacktestRun records the end of a series' active run; done is false while the run is still active.
func (s *Service) settleBacktestRun(ctx context.Context, series model.BacktestSeries) (model.BacktestSeries, bool, error) {
	run, err := s.runs.FindByID(ctx, series.ActiveRunID)
	if err != nil {
		return series, false, err
	}
	if run.Status.IsActive() {
		return series, false, nil
	}
	now := s.now()
	series.ActiveRunID, series.UpdatedAt = "", now
	if run.Status == model.RunCompleted {
		next := series.NextAt.Add(time.Duration(series.StepHours) * time.Hour)
		if next.After(series.To) {
			series.Status, series.NextAt, series.FinishedAt = model.BacktestCompleted, nil, &now
		} else {
			series.NextAt = &next
		}
	} else {
		series.Status, series.NextAt, series.FinishedAt = model.BacktestFailed, nil, &now
		series.Error = fmt.Sprintf("run %s ended %s", run.ID, run.Status)
	}
	saved, err := s.options.Backtests.Save(ctx, series)
	if err != nil {
		return series, false, err
	}
	s.logger.InfoContext(ctx, "backtest series run settled", "series_id", series.ID, "run_id", run.ID, "run_status", run.Status, "status", saved.Status)
	return saved, true, nil
}

// startBacktestRun creates the EVALUATE run of the series' next time, in its topic namespace, when no run is active.
func (s *Service) startBacktestRun(ctx context.Context, series model.BacktestSeries) error {
	if s.options.Processing == nil {
		return model.ErrProcessingNotConfigured
	}
	active, err := s.runs.Active(ctx)
	if err != nil || active != nil {
		return err
	}
	series, err = s.pinLegacyBacktest(ctx, series)
	if err != nil {
		return err
	}
	parameters, err := model.CloneProcessingParameters(*series.Parameters)
	if err != nil {
		return err
	}
	parameters.TopicNamespace = series.Name
	at := *series.NextAt
	run := model.NewRun(s.newID(), s.newID(), model.KindEvaluate, nil, &at, &parameters, s.now())
	run.Trigger = model.TriggerBacktest
	run.ConfigRevision, run.Overrides = series.ConfigRevision, model.CloneConfigChanges(series.Overrides)
	created, _, err := s.runs.Create(ctx, run)
	if errors.Is(err, model.ErrRunAlreadyActive) {
		return nil
	}
	if err != nil {
		return err
	}
	series.RunIDs = append(series.RunIDs, created.ID)
	series.ActiveRunID, series.UpdatedAt = created.ID, s.now()
	if _, err := s.options.Backtests.Save(ctx, series); err != nil {
		return err
	}
	s.logger.InfoContext(ctx, "backtest series run created", "series_id", series.ID, "run_id", created.ID, "evaluated_at", at)
	s.advanceBestEffort(ctx, created)
	return nil
}

// pinLegacyBacktest persists a missing series snapshot before dispatch, preferring its newest stored run.
// A legacy series without a prior parameter snapshot pins the current configuration once. CAS conflicts and read errors stop dispatch.
func (s *Service) pinLegacyBacktest(ctx context.Context, series model.BacktestSeries) (model.BacktestSeries, error) {
	if series.Parameters != nil {
		return series, nil
	}
	for index := len(series.RunIDs) - 1; index >= 0; index-- {
		run, err := s.runs.FindByID(ctx, series.RunIDs[index])
		if err != nil {
			return series, fmt.Errorf("read legacy backtest run %s: %w", series.RunIDs[index], err)
		}
		if run.Parameters == nil {
			continue
		}
		parameters, err := model.CloneProcessingParameters(*run.Parameters)
		if err != nil {
			return series, err
		}
		parameters.TopicNamespace = ""
		series.Parameters, series.ConfigRevision, series.Overrides = &parameters, run.ConfigRevision, model.CloneConfigChanges(run.Overrides)
		break
	}
	if series.Parameters == nil {
		parameters, revision, applied, err := s.backtestSnapshot(ctx, model.NormalizeConfigValues(series.ParameterOverrides))
		if err != nil {
			return series, err
		}
		series.Parameters, series.ConfigRevision, series.Overrides = parameters, revision, applied
	}
	series.UpdatedAt = s.now()
	return s.options.Backtests.Save(ctx, series)
}
