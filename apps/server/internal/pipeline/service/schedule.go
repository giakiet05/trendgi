package service

import (
	"context"
	"github.com/giakiet05/thesis/apps/server/internal/events"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// currentSchedule returns the stored schedule, or the environment defaults when no store is set.
func (s *Service) currentSchedule(ctx context.Context) (model.IngestSchedule, error) {
	if s.options.Schedule == nil {
		return s.options.IngestDefaults, nil
	}
	return s.options.Schedule.Current(ctx, s.options.IngestDefaults, s.now())
}

// GetSchedule returns the automatic INGEST schedule and, while it is enabled, the next due time.
//
// Errors: database errors.
func (s *Service) GetSchedule(ctx context.Context) (model.IngestScheduleView, error) {
	current, err := s.currentSchedule(ctx)
	if err != nil {
		return model.IngestScheduleView{}, err
	}
	return s.scheduleView(current), nil
}

// UpdateSchedule replaces the schedule at expectedRevision; a request that changes nothing returns it unchanged.
//
// Errors: ValidationError for an invalid anchor, interval or timezone; ErrScheduleRevisionConflict; database errors.
func (s *Service) UpdateSchedule(ctx context.Context, expectedRevision int64, next model.IngestSchedule) (model.IngestScheduleView, error) {
	current, err := s.currentSchedule(ctx)
	if err != nil {
		return model.IngestScheduleView{}, err
	}
	if s.options.Schedule == nil || current.Revision != expectedRevision {
		return model.IngestScheduleView{}, model.ErrScheduleRevisionConflict
	}
	if _, err := next.Plan(); err != nil {
		return model.IngestScheduleView{}, err
	}
	if next.Enabled == current.Enabled && next.AnchorTime == current.AnchorTime && next.IntervalMinutes == current.IntervalMinutes && next.Timezone == current.Timezone {
		return s.scheduleView(current), nil
	}
	next.Revision, next.UpdatedAt = current.Revision+1, s.now()
	if err := s.options.Schedule.Update(ctx, expectedRevision, next); err != nil {
		return model.IngestScheduleView{}, err
	}
	s.publish(events.Event{Type: events.TypePipelineSchedule})
	s.logger.InfoContext(ctx, "ingest schedule updated", "revision", next.Revision, "enabled", next.Enabled,
		"anchor_time", next.AnchorTime, "interval_minutes", next.IntervalMinutes, "timezone", next.Timezone)
	return s.scheduleView(next), nil
}

// scheduleView adds the next due time to an enabled, valid schedule.
func (s *Service) scheduleView(current model.IngestSchedule) model.IngestScheduleView {
	view := model.IngestScheduleView{IngestSchedule: current}
	if !current.Enabled {
		return view
	}
	plan, err := current.Plan()
	if err != nil {
		return view
	}
	next := plan.Next(s.now())
	// A slot already due but skipped because the schedule changed after it is not the next run.
	for next.Before(current.UpdatedAt) {
		next = plan.Next(next)
	}
	view.NextRunAt = &next
	return view
}
