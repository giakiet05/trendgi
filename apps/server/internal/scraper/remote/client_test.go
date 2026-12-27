package remote

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

const testCommandID = "019a0000-0000-7000-8000-000000000001"
const testPollID = "019a0000-0000-7000-8000-000000000002"

// TestClientCompleteCommand verifies the private JSON contract and default omission.
func TestClientCompleteCommand(t *testing.T) {
	var captured map[string]json.RawMessage
	responseSource := model.SourceNews
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == "POST" {
			captured = nil
			if r.URL.Path != "/internal/polls" || r.Header.Get("Content-Type") != "application/json" {
				t.Error("invalid command request")
			}
			if err := json.NewDecoder(r.Body).Decode(&captured); err != nil {
				t.Error(err)
			}
			w.WriteHeader(202)
		}
		fixture := snapshotFixture()
		fixture.Source = responseSource
		if err := json.NewEncoder(w).Encode(fixture); err != nil {
			t.Error(err)
		}
	}))
	defer server.Close()
	client := testClient(t, server.URL)
	limit := 2
	input := model.PollInput{Targets: []model.PollTarget{{Kind: "SEED", TargetKey: "example.org", DisplayName: "Example", ChannelConfig: &model.SeedChannelConfig{PublisherID: "example", FeedURLs: []string{"https://example.org/rss"}}}}, Options: &model.RuntimeOverrides{ItemLimitPerFeed: &limit}}
	snapshot, err := client.Submit(context.Background(), model.SourceNews, testCommandID, input)
	if err != nil || snapshot.PollID != testPollID {
		t.Fatalf("submit: %#v %v", snapshot, err)
	}
	if string(captured["command_id"]) != `"`+testCommandID+`"` || string(captured["options"]) != `{"item_limit_per_feed":2}` || !strings.Contains(string(captured["targets"]), `"publisher_id":"example"`) {
		t.Fatalf("bad command: %s", captured)
	}
	input.Options = nil
	if _, err := client.Submit(context.Background(), model.SourceNews, testCommandID, input); err != nil {
		t.Fatal(err)
	}
	if _, exists := captured["options"]; exists {
		t.Fatal("omitted overrides became explicit defaults")
	}
	disabled, enabled := false, true
	responseSource = model.SourceYouTube
	input.Options = &model.RuntimeOverrides{DownloadImages: &disabled, FetchTranscript: &enabled}
	if _, err := client.Submit(context.Background(), model.SourceYouTube, testCommandID, input); err != nil {
		t.Fatal(err)
	}
	if string(captured["options"]) != `{"download_images":false,"fetch_transcript":true}` {
		t.Fatalf("collection flags were not forwarded: %s", captured["options"])
	}
	if _, err := client.Get(context.Background(), model.SourceYouTube, testPollID); err != nil {
		t.Fatal(err)
	}
}

// TestClientFailures checks bounded failures, identity checks, and safe classifications.
func TestClientFailures(t *testing.T) {
	for _, test := range []struct {
		name, method string
		status       int
		body         string
		want         error
		rejection    string
	}{
		{"busy", "POST", 409, `{"detail":{"code":"SCRAPER_BUSY","message":"secret"}}`, model.ErrScraperUnavailable, "SCRAPER_BUSY"},
		{"invalid target", "POST", 422, `{"detail":{"code":"INVALID_TARGET"}}`, model.ErrScraperUnavailable, "INVALID_TARGET"},
		{"lost poll", "GET", 404, `{"detail":{"code":"POLL_NOT_FOUND"}}`, model.ErrPollNotFound, ""},
		{"proxy failure", "POST", 502, `secret`, model.ErrScraperUnavailable, ""},
		{"malformed", "POST", 202, `{`, model.ErrScraperUnavailable, ""},
		{"oversize", "POST", 202, strings.Repeat("x", (1<<20)+1), model.ErrScraperUnavailable, ""},
		{"redirect", "POST", 307, ``, model.ErrScraperUnavailable, ""},
		{"invalid snapshot", "POST", 202, `{"state":"COMPLETED"}`, model.ErrScraperUnavailable, ""},
	} {
		t.Run(test.name, func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
				w.WriteHeader(test.status)
				if _, err := w.Write([]byte(test.body)); err != nil {
					t.Error(err)
				}
			}))
			defer server.Close()
			client := testClient(t, server.URL)
			var err error
			if test.method == "GET" {
				_, err = client.Get(context.Background(), model.SourceNews, testPollID)
			} else {
				_, err = client.Submit(context.Background(), model.SourceNews, testCommandID, model.PollInput{})
			}
			if !errors.Is(err, test.want) || strings.Contains(err.Error(), "secret") {
				t.Fatalf("unsafe classification: %v", err)
			}
			var rejection *model.PollRejection
			if errors.As(err, &rejection) != (test.rejection != "") {
				t.Fatalf("ambiguous rejection: %v", err)
			}
			if rejection != nil && rejection.Code != test.rejection {
				t.Fatal(rejection)
			}
		})
	}
}

// TestClientIdentityAndCancellation checks mismatched IDs and parent cancellation.
func TestClientIdentityAndCancellation(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		if err := json.NewEncoder(w).Encode(snapshotFixture()); err != nil {
			t.Error(err)
		}
	}))
	defer server.Close()
	client := testClient(t, server.URL)
	if _, err := client.Get(context.Background(), model.SourceNews, testCommandID); !errors.Is(err, model.ErrScraperUnavailable) {
		t.Fatal(err)
	}
	if _, err := client.Submit(context.Background(), model.SourceNews, testPollID, model.PollInput{}); !errors.Is(err, model.ErrScraperUnavailable) {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err := client.Get(ctx, model.SourceNews, testPollID); !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
	for _, endpoint := range []string{"", "file:///tmp/test", "http://user:password@localhost", "http://localhost/?secret=x"} {
		urls := map[model.Source]string{model.SourceNews: endpoint}
		if _, err := NewClient(urls, time.Second); err == nil {
			t.Fatalf("accepted URL %s", endpoint)
		}
	}
}

// TestSnapshotValidation checks terminal evidence and nonnegative aggregate counters.
func TestSnapshotValidation(t *testing.T) {
	now := time.Now().UTC()
	s := snapshotFixture()
	s.State, s.FinishedAt = model.RunCompleted, &now
	if validSnapshot(s, model.SourceNews) {
		t.Fatal("completed without result")
	}
	s.Result = &model.PollResult{HealthStatus: "DEGRADED", RunCounts: model.RunCounts{TargetsRequested: 2, TargetsFailed: 1}}
	if !validSnapshot(s, model.SourceNews) {
		t.Fatal("valid degraded completion rejected")
	}
	s.Result.TargetsFailed = 3
	if validSnapshot(s, model.SourceNews) {
		t.Fatal("invalid counters accepted")
	}
	s.Result.TargetsFailed, s.Result.TargetsNotAttempted = 1, 2
	if validSnapshot(s, model.SourceNews) {
		t.Fatal("more outcomes than targets accepted")
	}
}

// TestSnapshotDecodesTargetOutcomes reads the exact JSON a scraper sends for a stopped poll.
func TestSnapshotDecodesTargetOutcomes(t *testing.T) {
	var result model.PollResult
	raw := `{"health_status":"DEGRADED","targets_requested":2,"targets_failed":0,"items_published":3,"targets_not_attempted":1,"rate_limit_pauses":1,
		"targets":[{"kind":"SEED","key":"a","state":"COMPLETED","item_count":3,"posts_per_day":2,"latest_published_at":"2026-12-24T09:00:00.120000Z","error_code":null},
		{"kind":"KEYWORD","key":"giá vàng","state":"NOT_ATTEMPTED","item_count":0,"posts_per_day":0,"latest_published_at":null,"error_code":null}]}`
	if err := json.Unmarshal([]byte(raw), &result); err != nil {
		t.Fatal(err)
	}
	if result.TargetsNotAttempted != 1 || result.RateLimitPauses != 1 || len(result.Targets) != 2 || result.Targets[0].PostsPerDay != 2 ||
		result.Targets[0].LatestPublishedAt == nil || result.Targets[1].LatestPublishedAt != nil || result.Targets[1].Key != "giá vàng" {
		t.Fatalf("result = %+v", result)
	}
}

// testClient uses the supplied test endpoint for all four fixed sources.
func testClient(t *testing.T, endpoint string) *Client {
	t.Helper()
	client, err := NewClient(map[model.Source]string{model.SourceThreads: endpoint, model.SourceTikTok: endpoint, model.SourceYouTube: endpoint, model.SourceNews: endpoint, model.SourceFacebook: endpoint}, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	return client
}

// snapshotFixture supplies a minimal accepted poll with canonical IDs.
func snapshotFixture() model.PollSnapshot {
	return model.PollSnapshot{PollID: testPollID, CommandID: testCommandID, Source: model.SourceNews, State: model.RunQueued, AcceptedAt: time.Now().UTC()}
}

// TestControlWireContract verifies PUT revisions, new states, and safe remote errors.
func TestControlWireContract(t *testing.T) {
	status := 200
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "PUT" || r.URL.Path != "/internal/polls/"+testPollID+"/control" {
			t.Error("invalid control route")
		}
		var body map[string]any
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			t.Error(err)
		}
		if body["action"] != "pause" || body["control_revision"] != float64(1) {
			t.Errorf("invalid control body: %#v", body)
		}
		w.WriteHeader(status)
		if status != 200 {
			code := "CONTROL_CONFLICT"
			if status == 404 {
				code = "POLL_NOT_FOUND"
			}
			if err := json.NewEncoder(w).Encode(map[string]any{"detail": map[string]string{"code": code}}); err != nil {
				t.Error(err)
			}
			return
		}
		fixture := snapshotFixture()
		now := time.Now().UTC()
		fixture.State, fixture.StartedAt, fixture.SnapshotRevision, fixture.ControlRevision = model.RunPaused, &now, 5, 1
		if err := json.NewEncoder(w).Encode(fixture); err != nil {
			t.Error(err)
		}
	}))
	defer server.Close()
	client := testClient(t, server.URL)
	snapshot, err := client.Control(context.Background(), model.SourceNews, testPollID, "pause", 1)
	if err != nil || snapshot.State != model.RunPaused || snapshot.SnapshotRevision != 5 {
		t.Fatalf("control: %#v %v", snapshot, err)
	}
	status = 409
	if _, err := client.Control(context.Background(), model.SourceNews, testPollID, "pause", 1); !errors.Is(err, model.ErrControlConflict) {
		t.Fatal(err)
	}
	status = 404
	if _, err := client.Control(context.Background(), model.SourceNews, testPollID, "pause", 1); !errors.Is(err, model.ErrPollNotFound) {
		t.Fatal(err)
	}
}
