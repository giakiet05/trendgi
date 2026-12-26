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
	// Queue is null for sources that run on their schedule instead of the crawl queue.
	Queue *queueStatusResponse `json:"queue"`
}

// queueTargetsResponse counts the active targets of one kind in the crawl queue.
type queueTargetsResponse struct {
	Active         int `json:"active"`
	Due            int `json:"due"`
	CrawledLastDay int `json:"crawled_last_day"`
	Failing        int `json:"failing"`
}

// queueStatusResponse is what the crawl queue is doing with one source.
type queueStatusResponse struct {
	State              model.QueueState     `json:"state"`
	WaitingFor         *model.Source        `json:"waiting_for"`
	PausedUntil        *string              `json:"paused_until"`
	StoppedAt          *string              `json:"stopped_at"`
	StopReason         *string              `json:"stop_reason"`
	NextBatchAt        *string              `json:"next_batch_at"`
	Seeds              queueTargetsResponse `json:"seeds"`
	Keywords           queueTargetsResponse `json:"keywords"`
	TargetDelaySeconds *float64             `json:"target_delay_seconds"`
	// KeywordsPausedUntil is set while only the keywords rest because the platform blocked a search.
	KeywordsPausedUntil *string `json:"keywords_paused_until"`
	// SearchBudget is null for sources without a daily search quota.
	SearchBudget *searchBudgetResponse `json:"search_budget"`
}

// searchBudgetResponse is how many of today's keyword searches a source has used.
type searchBudgetResponse struct {
	Used    int     `json:"used"`
	Limit   int     `json:"limit"`
	ResetAt *string `json:"reset_at"`
}

// newQueueStatusResponse maps a queue status to JSON, writing empty values as null.
func newQueueStatusResponse(status model.QueueStatus) *queueStatusResponse {
	response := &queueStatusResponse{State: status.State, PausedUntil: optionalRunTime(status.PausedUntil), StoppedAt: optionalRunTime(status.StoppedAt),
		NextBatchAt: optionalRunTime(status.NextBatchAt), Seeds: queueTargetsResponse(status.Seeds), Keywords: queueTargetsResponse(status.Keywords),
		KeywordsPausedUntil: optionalRunTime(status.KeywordsPausedUntil)}
	if status.SearchBudget > 0 {
		response.SearchBudget = &searchBudgetResponse{Used: status.SearchesUsed, Limit: status.SearchBudget, ResetAt: optionalRunTime(status.SearchResetAt)}
	}
	if status.WaitingFor != "" {
		response.WaitingFor = &status.WaitingFor
	}
	if status.StopReason != "" {
		response.StopReason = &status.StopReason
	}
	if status.TargetDelaySeconds > 0 {
		response.TargetDelaySeconds = &status.TargetDelaySeconds
	}
	return response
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
	if item.Queue != nil {
		result.Queue = newQueueStatusResponse(*item.Queue)
	}
	return result
}
