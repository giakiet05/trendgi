package dto

import (
	"encoding/json"
	"testing"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// TestDecodeReplacementTargetScope maps an omitted or null schedule scope to ALL and keeps an explicit one.
func TestDecodeReplacementTargetScope(t *testing.T) {
	t.Parallel()

	for _, test := range []struct {
		name  string
		extra string
		want  model.RunTargetScope
	}{{"omitted", "", model.RunTargetsAll}, {"null", `,"target_scope":null`, model.RunTargetsAll}, {"seeds", `,"target_scope":"SEEDS"`, model.RunTargetsSeeds}} {
		t.Run(test.name, func(t *testing.T) {
			t.Parallel()
			var request ReplaceConfigRequest
			body := `{"expected_revision":1,"is_enabled":true,"runtime_overrides":null,` +
				`"schedule":{"is_enabled":true,"timezone":"Asia/Ho_Chi_Minh","anchor_time":"06:00","interval_minutes":360` + test.extra + `}}`
			if err := json.Unmarshal([]byte(body), &request); err != nil {
				t.Fatalf("unmarshal request: %v", err)
			}
			_, replacement, err := request.DecodeReplacement()
			if err != nil || replacement.Schedule.TargetScope != test.want {
				t.Fatalf("scope = %q, err = %v", replacement.Schedule.TargetScope, err)
			}
		})
	}
}

// TestConfigResponseLegacyScope reports ALL for a schedule stored before target_scope existed.
func TestConfigResponseLegacyScope(t *testing.T) {
	t.Parallel()

	response := NewConfigResponse(model.ScraperConfig{Source: model.SourceNews})
	if response.Schedule.TargetScope != model.RunTargetsAll {
		t.Fatalf("scope = %q", response.Schedule.TargetScope)
	}
}
