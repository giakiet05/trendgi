package dto

import (
	"errors"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// TestKeywordRequestRequiredFields verifies omission/null differ from explicit false.
func TestKeywordRequestRequiredFields(t *testing.T) {
	query, active := "test", false
	for _, test := range []struct {
		request KeywordRequest
		field   string
	}{
		{KeywordRequest{IsActive: &active}, "query"},
		{KeywordRequest{Query: &query}, "is_active"},
	} {
		_, err := test.request.DecodeReplacement()
		var validation *ValidationError
		if !errors.As(err, &validation) || validation.Field != test.field {
			t.Fatalf("unexpected required field: %v", err)
		}
	}
	replacement, err := (KeywordRequest{Query: &query, IsActive: &active}).DecodeReplacement()
	if err != nil || replacement.Query != query || replacement.IsActive {
		t.Fatalf("lost explicit false: %#v %v", replacement, err)
	}
}

// TestKeywordQueryParsing checks defaults, allowed filters/sorts, and strict failures.
func TestKeywordQueryParsing(t *testing.T) {
	defaults, err := ParseKeywordQuery("")
	if err != nil || defaults.PageNumber != 1 || defaults.PageSize != 20 || defaults.Sort != model.KeywordSortQuery || defaults.Origin != nil || defaults.IsActive != nil || defaults.Descending {
		t.Fatalf("bad defaults: %#v %v", defaults, err)
	}
	for _, sort := range []string{"query", "created_at", "updated_at", "-query", "-created_at", "-updated_at"} {
		options, err := ParseKeywordQuery("filter[is_active]=false&filter[origin]=TOPIC&page[number]=2&page[size]=100&sort=" + sort)
		if err != nil || options.PageNumber != 2 || options.PageSize != 100 || options.IsActive == nil || *options.IsActive || options.Origin == nil || *options.Origin != model.KeywordOriginTopic || options.Descending != (sort[0] == '-') {
			t.Fatalf("bad parsed query: %#v %v", options, err)
		}
	}
	if _, err := ParseKeywordQuery("filter[is_active]=true&filter[origin]=USER"); err != nil {
		t.Fatal(err)
	}
	for _, query := range []string{
		"extra=1", "filter[is_active]=1", "filter[origin]=user", "filter[origin]=",
		"filter[origin]=USER&filter[origin]=TOPIC", "page[number]=abc", "page[number]=0", "page[size]=101",
		"page[number]=9223372036854775807&page[size]=100", "page[number]=9223372036854775808", "page[size]=1.2",
		"sort=source", "sort=", "sort=--query", "bad=%zz", "sort=query;sort=created_at",
	} {
		t.Run(query, func(t *testing.T) {
			if _, err := ParseKeywordQuery(query); err == nil {
				t.Fatal("accepted invalid query")
			}
		})
	}
}

// TestKeywordResponseTimeAndOrigin checks UTC timestamp and Topic provenance mapping.
func TestKeywordResponseTimeAndOrigin(t *testing.T) {
	topicID := "019a0000-0000-7000-8000-000000000002"
	when := time.Date(2026, 11, 1, 7, 0, 0, 0, time.FixedZone("test", 7*3600))
	response := NewKeywordResponse(model.ScraperKeyword{ID: "id", Source: model.SourceTikTok, Query: "x", Origin: model.KeywordOrigin{Type: model.KeywordOriginTopic, TopicID: &topicID}, CreatedAt: when, UpdatedAt: when})
	if response.ID != "id" || response.Source != model.SourceTikTok || response.Query != "x" || response.Origin.TopicID == nil || *response.Origin.TopicID != topicID || response.Origin.Type != model.KeywordOriginTopic || response.CreatedAt != "2026-11-01T00:00:00Z" || response.UpdatedAt != response.CreatedAt {
		t.Fatalf("bad response mapping: %#v", response)
	}
}
