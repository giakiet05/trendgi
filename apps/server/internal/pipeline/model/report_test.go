package model

import (
	"slices"
	"testing"
	"time"
)

func TestBuildRunReportVerdicts(t *testing.T) {
	start := time.Date(2026, 12, 31, 10, 9, 0, 0, time.UTC)
	end := start.Add(14*time.Minute + 36*time.Second)

	// Clean run -> OK.
	okRun := PipelineRun{
		ID:         "01a2cb93",
		Status:     RunCompleted,
		StartedAt:  &start,
		FinishedAt: &end,
		Parameters: &ProcessingParameters{Writing: WritingParameters{TopicEffort: "none", FacetEffort: "none"}},
		Steps: []Step{
			{Name: StepSealInput, Status: StepCompleted, Attempts: []Attempt{{Number: 1, Status: StepCompleted, PeakRSSMB: int64Ptr(110), Counts: map[string]int64{"records_sealed": 13246}}}},
			{Name: StepClusterDocuments, Status: StepCompleted, Attempts: []Attempt{{Number: 1, Status: StepCompleted, PeakRSSMB: int64Ptr(2500)}}},
			{Name: StepAnalyzeTopics, Status: StepCompleted, Attempts: []Attempt{{Number: 1, Status: StepCompleted, PeakRSSMB: int64Ptr(852), Counts: map[string]int64{
				"topics_analyzed": 49, "topics_reused": 29, "llm_input_tokens": 3080530, "llm_output_tokens": 701399,
			}}}},
		},
	}
	okRep := BuildRunReport(okRun, 3072, 85)
	if okRep.Verdict != VerdictOK || len(okRep.Warnings) != 0 {
		t.Fatalf("expected OK without warnings, got %+v", okRep)
	}
	if okRep.PeakRSSMB == nil || *okRep.PeakRSSMB != 2500 || okRep.PeakRSSStep != string(StepClusterDocuments) {
		t.Fatalf("unexpected peak RSS: %+v %q", okRep.PeakRSSMB, okRep.PeakRSSStep)
	}
	if okRep.RecordsSealed != 13246 || okRep.TopicsAnalyzed != 49 || okRep.DurationMs != (14*60+36)*1000 {
		t.Fatalf("unexpected summary metrics: %+v", okRep)
	}

	// Reasoning leak + incomplete topics + high RAM -> WARNING.
	warnRun := PipelineRun{
		ID:     "01a2c8f7",
		Status: RunCompleted,
		Steps: []Step{
			{Name: StepClusterDocuments, Status: StepCompleted, Attempts: []Attempt{{Number: 1, Status: StepCompleted, PeakRSSMB: int64Ptr(2700)}}},
			{Name: StepAnalyzeTopics, Status: StepCompleted, Attempts: []Attempt{{Number: 1, Status: StepCompleted, Counts: map[string]int64{
				"topics_analyzed": 5, "topics_incomplete": 26, "llm_unexpected_reasoning_calls": 12,
			}}}},
		},
	}
	warnRep := BuildRunReport(warnRun, 3072, 85)
	if warnRep.Verdict != VerdictWarning {
		t.Fatalf("expected WARNING, got %s (%+v)", warnRep.Verdict, warnRep.Warnings)
	}
	for _, want := range []string{WarningTopicsIncomplete, WarningUnexpectedReasoning, WarningHighMemoryUsage} {
		if !slices.Contains(warnRep.Warnings, want) {
			t.Fatalf("missing warning %s in %v", want, warnRep.Warnings)
		}
	}

	// Failed step with LLM_CREDIT_EXHAUSTED -> FAILED.
	failRun := PipelineRun{
		ID:     "01a2ca41",
		Status: RunFailed,
		Error:  &RunError{Code: "LLM_CREDIT_EXHAUSTED", Message: "HTTP 402"},
		Steps: []Step{
			{Name: StepAnalyzeTopics, Status: StepFailed, Attempts: []Attempt{{Number: 1, Status: StepFailed, Error: &RunError{Code: "LLM_CREDIT_EXHAUSTED", Message: "HTTP 402"}}}},
		},
	}
	failRep := BuildRunReport(failRun, 3072, 85)
	if failRep.Verdict != VerdictFailed || failRep.ErrorCode != "LLM_CREDIT_EXHAUSTED" {
		t.Fatalf("expected FAILED/LLM_CREDIT_EXHAUSTED, got %+v", failRep)
	}
}
