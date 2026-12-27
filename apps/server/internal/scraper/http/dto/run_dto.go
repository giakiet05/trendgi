package dto

import (
	"net/url"
	"strconv"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// RunResponse exposes execution metadata without the internal command snapshot.
type RunResponse struct {
	ControlRevision             int64            `json:"control_revision"`
	ControlAction               string           `json:"control_action"`
	AcknowledgedControlRevision int64            `json:"acknowledged_control_revision"`
	ControlRequestedAt          *string          `json:"control_requested_at"`
	ID                          string           `json:"id"`
	CommandID                   string           `json:"command_id"`
	ScraperPollID               *string          `json:"scraper_poll_id"`
	Source                      model.Source     `json:"source"`
	Trigger                     model.RunTrigger `json:"trigger"`
	// ScheduledFor is the schedule slot of a SCHEDULED run; null for manual runs.
	ScheduledFor     *string              `json:"scheduled_for"`
	TargetScope      model.RunTargetScope `json:"target_scope"`
	Status           model.RunStatus      `json:"status"`
	HealthStatus     *string              `json:"health_status"`
	ConfigRevision   int64                `json:"config_revision"`
	RequestedAt      string               `json:"requested_at"`
	StartedAt        *string              `json:"started_at"`
	FinishedAt       *string              `json:"finished_at"`
	PausedAt         *string              `json:"paused_at"`
	PausedDurationMs int64                `json:"paused_duration_ms"`
	Counts           model.RunCounts      `json:"counts"`
	Error            *model.RunError      `json:"error"`
	// Options are the runtime settings frozen into the run at dispatch (null: the scraper defaults).
	Options *runtimeOverridesPayload `json:"options"`
	// Targets counts the frozen targets by kind.
	Targets RunTargetsResponse `json:"targets"`
}

// RunDayResponse sums the runs of one source on one local calendar day.
type RunDayResponse struct {
	Day                 string       `json:"day"`
	Source              model.Source `json:"source"`
	Runs                int64        `json:"runs"`
	Active              int64        `json:"active"`
	Completed           int64        `json:"completed"`
	Failed              int64        `json:"failed"`
	Cancelled           int64        `json:"cancelled"`
	Unknown             int64        `json:"unknown"`
	Manual              int64        `json:"manual"`
	Scheduled           int64        `json:"scheduled"`
	Queued              int64        `json:"queued"`
	TargetsRequested    int64        `json:"targets_requested"`
	TargetsFailed       int64        `json:"targets_failed"`
	TargetsNotAttempted int64        `json:"targets_not_attempted"`
	ItemsPublished      int64        `json:"items_published"`
	LastRequestedAt     string       `json:"last_requested_at"`
	DurationMs          int64        `json:"duration_ms"`
}

// NewRunDayResponse maps a day sum to its public JSON shape.
func NewRunDayResponse(day model.RunDay) RunDayResponse {
	return RunDayResponse{Day: day.Day, Source: day.Source, Runs: day.Runs, Active: day.Active, Completed: day.Completed, Failed: day.Failed,
		Cancelled: day.Cancelled, Unknown: day.Unknown, Manual: day.Manual, Scheduled: day.Scheduled, Queued: day.Queued, TargetsRequested: day.TargetsRequested, TargetsFailed: day.TargetsFailed,
		TargetsNotAttempted: day.TargetsNotAttempted, ItemsPublished: day.ItemsPublished, LastRequestedAt: formatAPITime(day.LastRequestedAt), DurationMs: day.DurationMs}
}

// RunTargetsResponse counts the seed channels and keywords a run was dispatched with.
type RunTargetsResponse struct {
	Seeds    int `json:"seeds"`
	Keywords int `json:"keywords"`
}

// NewRunResponse maps timestamps and deliberately excludes frozen target input.
func NewRunResponse(run model.ScraperRun) RunResponse {
	return RunResponse{ControlRevision: run.ControlRevision, ControlAction: run.ControlAction, AcknowledgedControlRevision: run.AcknowledgedControlRevision, ControlRequestedAt: optionalRunTime(run.ControlRequestedAt), ID: run.ID, CommandID: run.CommandID, ScraperPollID: run.ScraperPollID, Source: run.Source, Trigger: run.Origin(), ScheduledFor: optionalRunTime(run.ScheduledFor), TargetScope: run.TargetScope.Effective(), Status: run.Status, HealthStatus: run.HealthStatus, ConfigRevision: run.ConfigRevision, RequestedAt: formatAPITime(run.RequestedAt), StartedAt: optionalRunTime(run.StartedAt), FinishedAt: optionalRunTime(run.FinishedAt), PausedAt: optionalRunTime(run.PausedAt), PausedDurationMs: run.PausedDurationMs, Counts: run.Counts, Error: run.Error,
		Options: newRuntimeOverridesPayload(run.Input.Options), Targets: runTargets(run.Input.Targets)}
}

// runTargets counts frozen targets by kind; kinds other than SEED and KEYWORD are not counted.
func runTargets(targets []model.PollTarget) RunTargetsResponse {
	var counts RunTargetsResponse
	for _, target := range targets {
		switch target.Kind {
		case "SEED":
			counts.Seeds++
		case "KEYWORD":
			counts.Keywords++
		}
	}
	return counts
}

// optionalRunTime preserves null when a lifecycle timestamp has not been observed.
func optionalRunTime(value *time.Time) *string {
	if value == nil {
		return nil
	}
	formatted := formatAPITime(*value)
	return &formatted
}

// ParseRunQuery validates the closed run-history filter and pagination contract.
func ParseRunQuery(raw string) (model.RunListOptions, error) {
	query := model.RunListOptions{PageNumber: 1, PageSize: 20, Sort: "requested_at", Descending: true}
	values, err := url.ParseQuery(raw)
	if err != nil {
		return query, newRequestValidationError("query", "must use valid query encoding")
	}
	for key, entries := range values {
		if len(entries) != 1 {
			return query, newRequestValidationError(key, "must appear only once")
		}
		value := entries[0]
		switch key {
		case "filter[source]":
			source := model.Source(value)
			query.Source = &source
		case "filter[status]":
			seen := make(map[model.RunStatus]bool)
			for _, entry := range strings.Split(value, ",") {
				status := model.RunStatus(entry)
				if seen[status] {
					return query, newRequestValidationError(key, "must not repeat a status")
				}
				seen[status] = true
				query.Statuses = append(query.Statuses, status)
			}
		case "filter[trigger]":
			trigger := model.RunTrigger(value)
			query.Trigger = &trigger
		case "filter[day]":
			if value == "" {
				return query, newRequestValidationError(key, "must be a date like 2026-12-25")
			}
			query.Day = value
		case "page[number]", "page[size]":
			number, err := strconv.ParseInt(value, 10, 64)
			if err != nil {
				return query, newRequestValidationError(key, "must be a positive integer")
			}
			if key == "page[number]" {
				query.PageNumber = number
			} else {
				query.PageSize = number
			}
		case "sort":
			query.Descending = strings.HasPrefix(value, "-")
			query.Sort = strings.TrimPrefix(value, "-")
		default:
			return query, newRequestValidationError(key, "is not allowed")
		}
	}
	return query, model.ValidateRunListOptions(query)
}
