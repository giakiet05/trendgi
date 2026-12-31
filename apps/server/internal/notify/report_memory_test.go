package notify

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/events"
)

func TestFormatRunSummaryAndMemoryAlertMessages(t *testing.T) {
	peak := int64(2680)
	msg := FormatRunSummaryMessage(PipelineRunReportSummary{
		RunID:                       "01a2c8f7-e672-7c97-9efd-7fc7a2a18bdf",
		Kind:                        "INGEST",
		Trigger:                     "SCHEDULED",
		Status:                      "COMPLETED",
		Verdict:                     "WARNING",
		Warnings:                    []string{"TOPICS_INCOMPLETE", "UNEXPECTED_REASONING_TOKENS"},
		DurationMs:                  863000,
		PeakRSSMB:                   &peak,
		PeakRSSStep:                 "CLUSTER_DOCUMENTS",
		MemoryLimitMB:               3072,
		RecordsSealed:               12000,
		TopicsAnalyzed:              5,
		TopicsIncomplete:            26,
		LLMInputTokens:              1234154,
		LLMOutputTokens:             520530,
		LLMUnexpectedReasoningCalls: 12,
		TopicEffort:                 "none",
	}, "https://admin.example")

	if !strings.Contains(msg.Subject, "[WARN]") || !strings.Contains(msg.Body, "rt>0=12") || !strings.Contains(msg.Body, "?view=report") {
		t.Fatalf("unexpected run summary message: %+v", msg)
	}

	memMsg := FormatMemoryAlertMessage([]MemoryAlert{{
		Namespace: "trendgi", Pod: "processor-abc", Container: "processor", UsedMB: 2700, LimitMB: 3072, Percent: 87.9,
	}}, 85, "https://admin.example", time.Date(2026, 12, 31, 10, 0, 0, 0, time.UTC))
	if !strings.Contains(memMsg.Subject, "85%") || !strings.Contains(memMsg.Body, "processor-abc") || !strings.Contains(memMsg.Body, "87.9%") {
		t.Fatalf("unexpected memory alert message: %+v", memMsg)
	}
}

func TestCheckMemoryOnceHonorsThresholdAndCooldown(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		q := r.URL.Query().Get("query")
		var val string
		switch {
		case strings.Contains(q, "100 *"):
			val = "88.5"
		case strings.Contains(q, "working_set_bytes"):
			val = "2850000000"
		default:
			val = "3221225472"
		}
		_ = json.NewEncoder(w).Encode(map[string]any{
			"status": "success",
			"data": map[string]any{
				"result": []map[string]any{{
					"metric": map[string]string{"namespace": "trendgi", "pod": "processor-1", "container": "processor"},
					"value":  []any{1700000000, val},
				}},
			},
		})
	}))
	defer srv.Close()

	settings := DefaultSettings()
	settings.TelegramEnabled = true
	settings.TelegramChatIDs = []string{"-100123"}
	store := &memoryStore{settings: settings}
	tg := &fakeNotifier{channel: ChannelTelegram, configured: true}
	now := time.Date(2026, 12, 31, 12, 0, 0, 0, time.UTC)
	svc, err := NewService(store, &stubReader{}, &fakeNotifier{channel: ChannelEmail}, tg, events.Nop{}, testLogger(), Options{
		Now:                         func() time.Time { return now },
		PrometheusURL:               srv.URL,
		MemoryAlertThresholdPercent: 85,
		MemoryAlertCooldown:         30 * time.Minute,
		HTTPClient:                  srv.Client(),
	})
	if err != nil {
		t.Fatalf("NewService failed: %v", err)
	}

	svc.checkMemoryOnce(context.Background())
	if len(tg.sent) != 1 {
		t.Fatalf("expected 1 memory alert, got %d", len(tg.sent))
	}
	// Within cooldown -> suppressed.
	now = now.Add(10 * time.Minute)
	svc.checkMemoryOnce(context.Background())
	if len(tg.sent) != 1 {
		t.Fatalf("expected cooldown suppression, got %d alerts", len(tg.sent))
	}
	// Past cooldown -> sends again.
	now = now.Add(25 * time.Minute)
	svc.checkMemoryOnce(context.Background())
	if len(tg.sent) != 2 {
		t.Fatalf("expected 2nd alert after cooldown, got %d", len(tg.sent))
	}
}
