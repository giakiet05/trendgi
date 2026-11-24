package dto

import "github.com/giakiet05/thesis/apps/server/internal/scraper/model"

// SummaryResponse distinguishes absent control configuration from disabled sources.
type SummaryResponse struct {
	Source        model.Source        `json:"source"`
	IsConfigured  bool                `json:"is_configured"`
	IsEnabled     *bool               `json:"is_enabled"`
	Schedule      *scheduleResponse   `json:"schedule"`
	Revision      *int64              `json:"revision"`
	ServiceStatus model.ServiceStatus `json:"service_status"`
	LastRun       *RunResponse        `json:"last_run"`
	NextRunAt     *string             `json:"next_run_at"`
}

// NewSummaryResponse maps bounded configuration and run projections to JSON.
func NewSummaryResponse(item model.ScraperSummary) SummaryResponse {
	result := SummaryResponse{Source: item.Source, ServiceStatus: item.ServiceStatus}
	if item.Config != nil {
		cfg := NewConfigResponse(*item.Config)
		result.IsConfigured = true
		result.IsEnabled = &cfg.IsEnabled
		result.Schedule = &cfg.Schedule
		result.Revision = &cfg.Revision
	}
	if item.LastRun != nil {
		run := NewRunResponse(*item.LastRun)
		result.LastRun = &run
	}
	result.NextRunAt = optionalRunTime(item.NextRunAt)
	return result
}
