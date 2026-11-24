// Package schedule computes due times of daily-anchored interval schedules.
//
// A schedule runs at a local anchor time each day and then every interval within the same
// local day; the sequence restarts at the next day's anchor (docs/04-api.md). Anchor 00:00
// with a 6 h interval therefore runs at 00:00, 06:00, 12:00 and 18:00.
package schedule

import (
	"errors"
	"fmt"
	"time"
)

// Plan is a validated schedule.
type Plan struct {
	location     *time.Location
	anchorHour   int
	anchorMinute int
	interval     time.Duration
}

// New validates a schedule.
//
// Parameters:
//   - timezone: IANA zone name, e.g. Asia/Ho_Chi_Minh ("Local" is rejected).
//   - anchor: first local time of each day as "15:04".
//   - interval: spacing between runs within a day; must be at least one minute.
//
// Returns the plan, or an error naming the invalid field.
func New(timezone, anchor string, interval time.Duration) (Plan, error) {
	if timezone == "" || timezone == "Local" {
		return Plan{}, errors.New("timezone must be an IANA zone name")
	}
	location, err := time.LoadLocation(timezone)
	if err != nil {
		return Plan{}, fmt.Errorf("timezone %q: %w", timezone, err)
	}
	clock, err := time.Parse("15:04", anchor)
	if err != nil || clock.Format("15:04") != anchor {
		return Plan{}, fmt.Errorf("anchor %q must be HH:MM", anchor)
	}
	if interval < time.Minute {
		return Plan{}, errors.New("interval must be at least one minute")
	}
	return Plan{location: location, anchorHour: clock.Hour(), anchorMinute: clock.Minute(), interval: interval}, nil
}

// Latest returns the most recent due time at or before now, in UTC.
//
// Parameters:
//   - now: current time.
//
// Returns the due time of today's latest slot, or of yesterday's last slot when today's
// anchor is still ahead.
func (p Plan) Latest(now time.Time) time.Time {
	local := now.In(p.location)
	for day := 0; day <= 1; day++ {
		date := local.AddDate(0, 0, -day)
		anchor := time.Date(date.Year(), date.Month(), date.Day(), p.anchorHour, p.anchorMinute, 0, 0, p.location)
		if anchor.After(local) {
			continue
		}
		dayEnd := time.Date(date.Year(), date.Month(), date.Day()+1, 0, 0, 0, 0, p.location)
		limit := local
		if !limit.Before(dayEnd) {
			limit = dayEnd.Add(-time.Nanosecond)
		}
		steps := limit.Sub(anchor) / p.interval
		return anchor.Add(steps * p.interval).UTC()
	}
	// Unreachable for valid plans: yesterday's anchor is always in the past.
	return time.Time{}
}

// Next returns the first due time strictly after now, in UTC.
//
// Parameters:
//   - now: current time.
//
// Returns the slot after the latest one on the same local day, or the next day's anchor when the
// latest slot was the last of its day.
func (p Plan) Next(now time.Time) time.Time {
	latest := p.Latest(now).In(p.location)
	dayEnd := time.Date(latest.Year(), latest.Month(), latest.Day()+1, 0, 0, 0, 0, p.location)
	if candidate := latest.Add(p.interval); candidate.Before(dayEnd) {
		return candidate.UTC()
	}
	return time.Date(dayEnd.Year(), dayEnd.Month(), dayEnd.Day(), p.anchorHour, p.anchorMinute, 0, 0, p.location).UTC()
}
