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
	ScheduledFor   *string              `json:"scheduled_for"`
	TargetScope    model.RunTargetScope `json:"target_scope"`
	Status         model.RunStatus      `json:"status"`
	HealthStatus   *string              `json:"health_status"`
	ConfigRevision int64                `json:"config_revision"`
	RequestedAt    string               `json:"requested_at"`
	StartedAt      *string              `json:"started_at"`
	FinishedAt     *string              `json:"finished_at"`
	Counts         model.RunCounts      `json:"counts"`
	Error          *model.RunError      `json:"error"`
}

// NewRunResponse maps timestamps and deliberately excludes frozen target input.
func NewRunResponse(run model.ScraperRun) RunResponse {
	return RunResponse{ControlRevision: run.ControlRevision, ControlAction: run.ControlAction, AcknowledgedControlRevision: run.AcknowledgedControlRevision, ControlRequestedAt: optionalRunTime(run.ControlRequestedAt), ID: run.ID, CommandID: run.CommandID, ScraperPollID: run.ScraperPollID, Source: run.Source, Trigger: run.Trigger, ScheduledFor: optionalRunTime(run.ScheduledFor), TargetScope: run.TargetScope.Effective(), Status: run.Status, HealthStatus: run.HealthStatus, ConfigRevision: run.ConfigRevision, RequestedAt: formatAPITime(run.RequestedAt), StartedAt: optionalRunTime(run.StartedAt), FinishedAt: optionalRunTime(run.FinishedAt), Counts: run.Counts, Error: run.Error}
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
