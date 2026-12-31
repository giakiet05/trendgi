package model

import (
	"slices"
	"time"
)

// Verdict constants summarize run health beyond raw execution status.
const (
	VerdictOK      = "OK"
	VerdictWarning = "WARNING"
	VerdictFailed  = "FAILED"
)

// Warning codes returned in RunReport.Warnings.
const (
	WarningTopicsIncomplete     = "TOPICS_INCOMPLETE"
	WarningTopicsFailed         = "TOPICS_FAILED"
	WarningPostPicksFailed      = "POST_PICKS_FAILED"
	WarningReviewsFailed        = "REVIEWS_FAILED"
	WarningFacetCallsFailed     = "FACET_CALLS_FAILED"
	WarningUnexpectedReasoning  = "UNEXPECTED_REASONING_TOKENS"
	WarningHighMemoryUsage      = "HIGH_MEMORY_USAGE"
)

const (
	// DefaultProcessorMemoryLimitMB is the fallback memory ceiling used when evaluating peak RSS percentages.
	DefaultProcessorMemoryLimitMB int64 = 3072
	// DefaultMemoryAlertThresholdPercent is the default RAM warning threshold.
	DefaultMemoryAlertThresholdPercent = 85
)

// RunReport aggregates execution timing, LLM health, topic outcomes and peak memory for one pipeline run.
type RunReport struct {
	Verdict                     string   `json:"verdict"`
	Warnings                    []string `json:"warnings"`
	DurationMs                  int64    `json:"duration_ms"`
	PeakRSSMB                   *int64   `json:"peak_rss_mb,omitempty"`
	PeakRSSStep                 string   `json:"peak_rss_step,omitempty"`
	MemoryLimitMB               int64    `json:"memory_limit_mb"`
	MemoryThresholdPercent      int      `json:"memory_threshold_percent"`
	RecordsSealed               int64    `json:"records_sealed"`
	TopicsCreated               int64    `json:"topics_created"`
	TopicsAnalyzed              int64    `json:"topics_analyzed"`
	TopicsReused                int64    `json:"topics_reused"`
	TopicsIncomplete            int64    `json:"topics_incomplete"`
	TopicsFailed                int64    `json:"topics_failed"`
	PostPicksFailed             int64    `json:"post_picks_failed"`
	ReviewsFailed               int64    `json:"reviews_failed"`
	FacetCallsFailed            int64    `json:"facet_calls_failed"`
	FacetsCreated               int64    `json:"facets_created"`
	FacetSummariesWritten       int64    `json:"facet_summaries_written"`
	TrendsOpened                int64    `json:"trends_opened"`
	TrendsUpdated               int64    `json:"trends_updated"`
	LLMInputTokens              int64    `json:"llm_input_tokens"`
	LLMOutputTokens             int64    `json:"llm_output_tokens"`
	LLMCacheHits                int64    `json:"llm_cache_hits"`
	LLMUnexpectedReasoningCalls int64    `json:"llm_unexpected_reasoning_calls"`
	TopicEffort                 string   `json:"topic_effort,omitempty"`
	FacetEffort                 string   `json:"facet_effort,omitempty"`
	ErrorCode                   string   `json:"error_code,omitempty"`
	ErrorMessage                string   `json:"error_message,omitempty"`
}

// BuildRunReport computes a unified health report for both the Admin Web UI and Telegram notifications.
//
// @param run Stored pipeline run snapshot.
// @param memoryLimitMB Processor memory limit in MiB; non-positive values use DefaultProcessorMemoryLimitMB.
// @param memoryThresholdPct Warning percentage threshold; values outside 1..100 use DefaultMemoryAlertThresholdPercent.
// @returns Aggregated RunReport with verdict (`OK`, `WARNING`, or `FAILED`) and structured warning codes.
func BuildRunReport(run PipelineRun, memoryLimitMB int64, memoryThresholdPct int) RunReport {
	if memoryLimitMB <= 0 {
		memoryLimitMB = DefaultProcessorMemoryLimitMB
	}
	if memoryThresholdPct <= 0 || memoryThresholdPct > 100 {
		memoryThresholdPct = DefaultMemoryAlertThresholdPercent
	}

	report := RunReport{
		Verdict:                VerdictOK,
		Warnings:               []string{},
		MemoryLimitMB:          memoryLimitMB,
		MemoryThresholdPercent: memoryThresholdPct,
	}
	if run.Parameters != nil {
		report.TopicEffort = run.Parameters.Writing.TopicEffort
		report.FacetEffort = run.Parameters.Writing.FacetEffort
	}
	if run.Error != nil {
		report.ErrorCode = run.Error.Code
		report.ErrorMessage = run.Error.Message
	}
	if run.StartedAt != nil && run.FinishedAt != nil && run.FinishedAt.After(*run.StartedAt) {
		report.DurationMs = run.FinishedAt.Sub(*run.StartedAt).Milliseconds()
	} else {
		worked := WorkedTime(run.Steps)
		report.DurationMs = worked.MS
	}

	stepFailed := false
	for i := range run.Steps {
		step := &run.Steps[i]
		if step.Status == StepFailed || step.Status == StepUnknown {
			stepFailed = true
		}
		for j := range step.Attempts {
			att := &step.Attempts[j]
			if att.PeakRSSMB != nil && (report.PeakRSSMB == nil || *att.PeakRSSMB > *report.PeakRSSMB) {
				peak := *att.PeakRSSMB
				report.PeakRSSMB = &peak
				report.PeakRSSStep = string(step.Name)
			}
			if att.Error != nil && report.ErrorCode == "" && (step.Status == StepFailed || step.Status == StepUnknown) {
				report.ErrorCode = att.Error.Code
				report.ErrorMessage = att.Error.Message
			}
		}
		last := step.LastAttempt()
		if last == nil || last.Counts == nil {
			continue
		}
		c := last.Counts
		report.LLMInputTokens += c["llm_input_tokens"]
		report.LLMOutputTokens += c["llm_output_tokens"]
		report.LLMCacheHits += c["llm_cache_hits"]
		report.LLMUnexpectedReasoningCalls += c["llm_unexpected_reasoning_calls"]
		switch step.Name {
		case StepSealInput:
			report.RecordsSealed += c["records_sealed"]
		case StepMatchTopics:
			report.TopicsCreated += c["topics_created"]
		case StepAnalyzeTopics:
			report.TopicsAnalyzed += c["topics_analyzed"]
			report.TopicsReused += c["topics_reused"]
			report.TopicsIncomplete += c["topics_incomplete"]
			report.TopicsFailed += c["topics_failed"]
			report.PostPicksFailed += c["post_picks_failed"]
			report.ReviewsFailed += c["reviews_failed"]
			report.FacetCallsFailed += c["facet_calls_failed"]
			report.FacetsCreated += c["facets_created"]
			report.FacetSummariesWritten += c["facet_summaries_written"]
		case StepDetectTrends:
			report.TrendsOpened += c["trends_opened"]
		case StepUpdateTrends:
			report.TrendsUpdated += c["trends_updated"]
		}
	}

	if report.TopicsIncomplete > 0 {
		report.Warnings = append(report.Warnings, WarningTopicsIncomplete)
	}
	if report.TopicsFailed > 0 {
		report.Warnings = append(report.Warnings, WarningTopicsFailed)
	}
	if report.PostPicksFailed > 0 {
		report.Warnings = append(report.Warnings, WarningPostPicksFailed)
	}
	if report.ReviewsFailed > 0 {
		report.Warnings = append(report.Warnings, WarningReviewsFailed)
	}
	if report.FacetCallsFailed > 0 {
		report.Warnings = append(report.Warnings, WarningFacetCallsFailed)
	}
	if report.LLMUnexpectedReasoningCalls > 0 {
		report.Warnings = append(report.Warnings, WarningUnexpectedReasoning)
	}
	if report.PeakRSSMB != nil && memoryLimitMB > 0 {
		pct := float64(*report.PeakRSSMB) / float64(memoryLimitMB) * 100
		if pct >= float64(memoryThresholdPct) {
			report.Warnings = append(report.Warnings, WarningHighMemoryUsage)
		}
	}
	slices.Sort(report.Warnings)

	if run.Status == RunFailed || run.Status == RunUnknown || stepFailed || run.Error != nil {
		report.Verdict = VerdictFailed
	} else if len(report.Warnings) > 0 {
		report.Verdict = VerdictWarning
	}
	return report
}

// WorkedDurationMs returns the total active duration across steps using standard UTC timestamps.
func WorkedDurationMs(start, end *time.Time) int64 {
	if start == nil || end == nil || !end.After(*start) {
		return 0
	}
	return end.Sub(*start).Milliseconds()
}
