package dto

import (
	"encoding/json"
	"strings"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// TestQueueStatusSearchFields writes the search budget and keyword pause, or null without them.
func TestQueueStatusSearchFields(t *testing.T) {
	at := time.Date(2026, 12, 26, 8, 0, 0, 0, time.UTC)
	tests := map[string]struct {
		status model.QueueStatus
		want   string
	}{
		"youtube": {model.QueueStatus{SearchesUsed: 41, SearchBudget: 90, SearchResetAt: &at, KeywordsPausedUntil: &at},
			`"keywords_paused_until":"2026-12-26T08:00:00Z","search_budget":{"used":41,"limit":90,"reset_at":"2026-12-26T08:00:00Z"}}`},
		"no budget": {model.QueueStatus{}, `"keywords_paused_until":null,"search_budget":null}`},
	}
	for name, test := range tests {
		t.Run(name, func(t *testing.T) {
			raw, err := json.Marshal(newQueueStatusResponse(test.status))
			if err != nil {
				t.Fatal(err)
			}
			if !strings.HasSuffix(string(raw), test.want) {
				t.Fatalf("json = %s", raw)
			}
		})
	}
}
