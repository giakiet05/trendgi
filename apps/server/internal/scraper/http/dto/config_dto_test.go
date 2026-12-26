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

// TestScheduleModeRoundTrip keeps an unset mode null and a chosen one as stored.
func TestScheduleModeRoundTrip(t *testing.T) {
	t.Parallel()

	for body, want := range map[string]model.ScheduleMode{"": "", `,"mode":null`: "", `,"mode":"QUEUE"`: model.ScheduleModeQueue} {
		schedule, err := decodeSchedule(json.RawMessage(`{"is_enabled":true,"timezone":"Asia/Ho_Chi_Minh","anchor_time":"06:00","interval_minutes":360` + body + `}`))
		if err != nil || schedule.Mode != want {
			t.Fatalf("%q: mode = %q, %v", body, schedule.Mode, err)
		}
		mode := NewConfigResponse(model.ScraperConfig{Schedule: schedule}).Schedule.Mode
		if (mode == nil) != (want == "") || mode != nil && *mode != want {
			t.Fatalf("%q: response mode = %v", body, mode)
		}
	}
}

// TestListFilters parses the crawl and day filters and rejects unusable values.
func TestListFilters(t *testing.T) {
	t.Parallel()

	if query, err := ParseSeedChannelQuery("filter[crawl]=SILENT"); err != nil || query.Crawl != model.SeedCrawlSilent {
		t.Fatalf("crawl = %+v, %v", query, err)
	}
	if query, err := ParseRunQuery("filter[day]=2026-12-25"); err != nil || query.Day != "2026-12-25" {
		t.Fatalf("day = %+v, %v", query, err)
	}
	for _, raw := range []string{"filter[crawl]=", "filter[crawl]=silent"} {
		if _, err := ParseSeedChannelQuery(raw); err == nil {
			t.Fatalf("accepted %q", raw)
		}
	}
	for _, raw := range []string{"filter[day]=", "filter[day]=25/12/2026", "filter[day]=2026-02-30"} {
		if _, err := ParseRunQuery(raw); err == nil {
			t.Fatalf("accepted %q", raw)
		}
	}
}
