package service

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/schedule"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// ScheduleConfigLister lists every provisioned source configuration.
type ScheduleConfigLister interface {
	FindAll(context.Context) ([]model.ScraperConfig, error)
}

// ScheduledRunFinder finds the run that served one schedule slot and the runs in progress.
type ScheduledRunFinder interface {
	FindScheduled(context.Context, model.Source, time.Time) (model.ScraperRun, error)
	ListActive(context.Context) ([]model.ScraperRun, error)
}

// ScheduledRunCreator starts the run of one schedule slot.
type ScheduledRunCreator interface {
	CreateScheduled(context.Context, model.Source, time.Time, model.RunTargetScope) (model.ScraperRun, bool, error)
}

// ScheduleService starts scraper runs at the slots of each source's stored schedule.
//
// Only the latest slot is considered, so a server that was down does not replay missed slots,
// and only slots at or after the configuration's last update, so enabling a schedule waits
// for its next due time.
// A slot whose source is busy (another run unfinished) is retried on later ticks until it runs.
type ScheduleService struct {
	configs  ScheduleConfigLister
	runs     ScheduledRunFinder
	creator  ScheduledRunCreator
	logger   *slog.Logger
	interval time.Duration
	now      func() time.Time
	// skipped remembers the slot last reported as not startable per source, to log it once.
	skipped map[model.Source]time.Time
	// queue crawls the sources in queue mode; their slots are ignored.
	queue *QueueService
}

// WithQueue leaves sources in queue mode to the crawl queue, shares its lanes, and returns the service.
func (s *ScheduleService) WithQueue(queue *QueueService) *ScheduleService {
	s.queue = queue
	return s
}

// NewScheduleService validates dependencies; it starts no goroutines.
//
// Parameters:
//   - configs: source configurations (schedule and enabled flags).
//   - runs: lookup of runs by schedule slot.
//   - creator: starts the run of a slot (RunService).
//   - logger: structured logger.
//   - interval: how often due slots are checked.
//
// Returns the service, or an error when a dependency is missing or the interval is not positive.
func NewScheduleService(configs ScheduleConfigLister, runs ScheduledRunFinder, creator ScheduledRunCreator, logger *slog.Logger,
	interval time.Duration) (*ScheduleService, error) {
	if configs == nil || runs == nil || creator == nil || logger == nil {
		return nil, errors.New("schedule dependencies are required")
	}
	if interval <= 0 {
		return nil, errors.New("schedule check interval must be positive")
	}
	return &ScheduleService{configs: configs, runs: runs, creator: creator, logger: logger, interval: interval, now: time.Now,
		skipped: map[model.Source]time.Time{}}, nil
}

// Run checks due slots immediately and then every interval until ctx is cancelled.
func (s *ScheduleService) Run(ctx context.Context) {
	ticker := time.NewTicker(s.interval)
	defer ticker.Stop()
	for {
		if err := s.DispatchDue(ctx); err != nil && ctx.Err() == nil {
			s.logger.ErrorContext(ctx, "scraper schedule check failed", "error", err)
		}
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}

// DispatchDue starts the latest slot of every enabled schedule that has no run yet.
//
// Returns the first error that prevented reading configurations; per-source failures are
// logged and do not stop the other sources. A slot whose browser lane is taken by another source waits.
func (s *ScheduleService) DispatchDue(ctx context.Context) error {
	if s.queue != nil {
		s.queue.starting.Lock()
		defer s.queue.starting.Unlock()
		clear(s.queue.waitingSlots)
	}
	configs, err := s.configs.FindAll(ctx)
	if err != nil {
		return err
	}
	now := s.now()
	for _, cfg := range configs {
		if !cfg.IsEnabled || !cfg.Schedule.IsEnabled || s.queue != nil && s.queue.Queued(cfg) {
			continue
		}
		plan, err := schedule.New(cfg.Schedule.Timezone, cfg.Schedule.AnchorTime, time.Duration(cfg.Schedule.IntervalMinutes)*time.Minute)
		if err != nil {
			s.logOnce(ctx, cfg.Source, time.Time{}, "scraper schedule invalid", err)
			continue
		}
		slot := plan.Latest(now)
		// A slot that passed before the schedule was enabled or edited was never promised; without
		// this check, enabling a schedule would immediately start yesterday's last slot.
		if slot.Before(cfg.UpdatedAt) {
			continue
		}
		if _, err := s.runs.FindScheduled(ctx, cfg.Source, slot); err == nil {
			continue
		} else if !errors.Is(err, model.ErrScraperRunNotFound) {
			s.logger.ErrorContext(ctx, "scheduled run lookup failed", "source", cfg.Source, "slot", slot, "error", err)
			continue
		}
		// Read per source: a slot started a moment ago already takes its lane.
		active, err := s.runs.ListActive(ctx)
		if err != nil {
			return fmt.Errorf("list active scraper runs: %w", err)
		}
		if occupant := laneOccupant(cfg.Source, active); occupant != "" {
			if s.queue != nil {
				s.queue.waitingSlots[cfg.Source] = true
			}
			s.logOnce(ctx, cfg.Source, slot, "scheduled scraper run waits for "+string(occupant), nil)
			continue
		}
		run, created, err := s.creator.CreateScheduled(ctx, cfg.Source, slot, cfg.Schedule.TargetScope)
		switch {
		case err == nil && created:
			delete(s.skipped, cfg.Source)
			s.logger.InfoContext(ctx, "scheduled scraper run started", "source", cfg.Source, "slot", slot, "run_id", run.ID)
		case errors.Is(err, model.ErrScraperRunAlreadyActive):
			s.logOnce(ctx, cfg.Source, slot, "scheduled scraper run waits for the active run", nil)
		case errors.Is(err, model.ErrNoActiveTargets), errors.Is(err, model.ErrScraperDisabled):
			s.logOnce(ctx, cfg.Source, slot, "scheduled scraper run not started", err)
		case err != nil:
			s.logger.ErrorContext(ctx, "scheduled scraper run failed", "source", cfg.Source, "slot", slot, "error", err)
		}
	}
	return nil
}

// logOnce reports a non-startable slot once per source and slot.
func (s *ScheduleService) logOnce(ctx context.Context, source model.Source, slot time.Time, message string, err error) {
	if previous, seen := s.skipped[source]; seen && previous.Equal(slot) {
		return
	}
	s.skipped[source] = slot
	if err != nil {
		s.logger.WarnContext(ctx, message, "source", source, "slot", slot, "error", err)
		return
	}
	s.logger.InfoContext(ctx, message, "source", source, "slot", slot)
}
