package dto

import (
	"encoding/json"
	"strings"
	"testing"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// TestRunQueryContract exercises the closed filters and pagination overflow boundary.
func TestRunQueryContract(t *testing.T) {
	for _, raw := range []string{"", "filter[source]=news&filter[status]=COMPLETED,UNKNOWN&filter[trigger]=MANUAL&page[number]=2&page[size]=100&sort=status"} {
		if _, err := ParseRunQuery(raw); err != nil {
			t.Fatal(err)
		}
	}
	for _, raw := range []string{"unknown=x", "page[size]=101", "page[number]=0", "page[number]=9223372036854775807&page[size]=100", "page[size]=a", "page[size]=1&page[size]=2", "filter[status]=QUEUED,QUEUED", "filter[status]=bad", "filter[source]=bad", "filter[trigger]=bad", "sort=source", "%zz=x"} {
		t.Run(raw, func(t *testing.T) {
			if _, err := ParseRunQuery(raw); err == nil {
				t.Fatalf("accepted %s", raw)
			}
		})
	}
}

// TestRunResponseHidesCommand verifies immutable command contents never reach HTTP.
func TestRunResponseHidesCommand(t *testing.T) {
	data, err := json.Marshal(NewRunResponse(model.ScraperRun{Input: model.PollInput{Targets: []model.PollTarget{{Query: "sensitive target"}}}}))
	if err != nil {
		t.Fatal(err)
	}
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(data, &fields); err != nil {
		t.Fatal(err)
	}
	for _, key := range []string{"input", "revision", "updated_at"} {
		if _, exists := fields[key]; exists {
			t.Fatalf("internal field leaked: %s", key)
		}
	}
	if strings.Contains(string(data), "sensitive target") {
		t.Fatal("frozen target leaked")
	}
	if !strings.Contains(string(data), `"started_at":null`) || !strings.Contains(string(data), `"error":null`) {
		t.Fatalf("nullable contract changed: %s", data)
	}
	if !strings.Contains(string(data), `"target_scope":"ALL"`) {
		t.Fatalf("legacy run lost its all-target scope: %s", data)
	}
}

// TestRunResponseShowsFrozenOptions exposes the runtime options and target counts the run was dispatched with,
// without the targets themselves.
func TestRunResponseShowsFrozenOptions(t *testing.T) {
	limit := 30
	run := model.ScraperRun{Input: model.PollInput{
		Options: &model.RuntimeOverrides{SeedItemLimit: &limit},
		Targets: []model.PollTarget{{Kind: "SEED", TargetKey: "vnexpress"}, {Kind: "SEED", TargetKey: "tuoitre"}, {Kind: "KEYWORD", Query: "bão"}},
	}}
	data, err := json.Marshal(NewRunResponse(run))
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(data), `"options":{"seed_item_limit":30}`) || !strings.Contains(string(data), `"targets":{"seeds":2,"keywords":1}`) {
		t.Fatalf("options or target counts missing: %s", data)
	}
	if strings.Contains(string(data), "vnexpress") || strings.Contains(string(data), "bão") {
		t.Fatal("frozen targets leaked")
	}
	data, err = json.Marshal(NewRunResponse(model.ScraperRun{}))
	if err != nil || !strings.Contains(string(data), `"options":null`) {
		t.Fatalf("runs without options must say null: %s %v", data, err)
	}
}
