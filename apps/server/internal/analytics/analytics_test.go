package analytics

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"os"
	"reflect"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/auth"
	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

type fakeReader struct {
	snapshot Snapshot
	err      error
	labels   []TrendLabelRow
}

func (f fakeReader) Snapshot(context.Context, string) (Snapshot, error) { return f.snapshot, f.err }

func (f fakeReader) SetTopicDomain(_ context.Context, _ string, domain *TopicDomain) (*TopicDomainOverride, error) {
	if f.err != nil || domain == nil {
		return nil, f.err
	}
	return &TopicDomainOverride{Value: *domain, UpdatedAt: "2026-12-06T00:00:00Z"}, nil
}

func (f fakeReader) HideTopic(_ context.Context, _ string, reason HideReason, note string) (*TopicHidden, error) {
	if f.err != nil {
		return nil, f.err
	}
	return &TopicHidden{Reason: reason, Note: note, At: "2026-11-23T00:00:00Z"}, nil
}

func (f fakeReader) UnhideTopic(context.Context, string) error { return f.err }

func (f fakeReader) ReinstateTopic(context.Context, string) error { return f.err }

func (f fakeReader) ListTopicChecks(context.Context, string) ([]TopicCheck, error) {
	return []TopicCheck{}, f.err
}

func (f fakeReader) DismissTrend(_ context.Context, id string, reason DismissReason, note string) (TrendDismissalUpdate, error) {
	by := DismissedByUser
	return TrendDismissalUpdate{TrendID: id, Status: TrendStatusDismissed, DismissedBy: &by,
		Dismissal: &TrendDismissal{Reason: reason, Note: note, StatusBefore: "RISING"}}, f.err
}

func (f fakeReader) RestoreTrend(_ context.Context, id string) (TrendDismissalUpdate, error) {
	return TrendDismissalUpdate{TrendID: id, Status: "RISING"}, f.err
}

func (f fakeReader) SetTrendLabel(_ context.Context, _ string, value *TrendLabelValue, note string) (*TrendLabel, error) {
	if f.err != nil || value == nil {
		return nil, f.err
	}
	return &TrendLabel{Value: *value, Note: note}, nil
}

func (f fakeReader) ListActions(context.Context, string) ([]ManualAction, error) {
	return []ManualAction{}, f.err
}

func (f fakeReader) ListTopicAnalyses(context.Context, string) ([]TopicAnalysisRecord, error) {
	return []TopicAnalysisRecord{}, f.err
}

func (f fakeReader) TrendLabels(context.Context) ([]TrendLabelRow, error) { return f.labels, f.err }
func (f fakeReader) Rename(_ context.Context, id string, value *string) (NameUpdate, error) {
	return NameUpdate{ID: id, Override: value}, f.err
}
func (f fakeReader) RequestReanalysis(_ context.Context, id string) (ReanalysisUpdate, error) {
	return ReanalysisUpdate{ID: id, RequestedAt: "2026-11-23T10:00:00Z"}, f.err
}

func (f fakeReader) EditEvent(_ context.Context, id, _ string, value EventValue) (EventsUpdate, error) {
	return EventsUpdate{ID: id, Events: []StoryEvent{{Date: value.Date, Text: value.Text, Major: value.Major}}, DeletedEvents: []StoryEvent{}}, f.err
}

func (f fakeReader) DeleteEvent(_ context.Context, id, _ string) (EventsUpdate, error) {
	return EventsUpdate{ID: id, Events: []StoryEvent{}, DeletedEvents: []StoryEvent{}}, f.err
}

func (f fakeReader) RestoreEvent(_ context.Context, id, _ string) (EventsUpdate, error) {
	return EventsUpdate{ID: id, Events: []StoryEvent{}, DeletedEvents: []StoryEvent{}}, f.err
}

func serve(t *testing.T, store Store) *httptest.ResponseRecorder {
	t.Helper()
	gin.SetMode(gin.TestMode)
	handler, err := NewHandler(store, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatalf("handler: %v", err)
	}
	router := gin.New()
	if err := handler.RegisterRoutes(router.Group("/api/v1/admin/analytics")); err != nil {
		t.Fatalf("routes: %v", err)
	}
	recorder := httptest.NewRecorder()
	router.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, "/api/v1/admin/analytics/snapshot", nil))
	return recorder
}

func TestSnapshotHandler(t *testing.T) {
	if _, err := NewHandler(nil, nil); err == nil {
		t.Fatal("expected missing dependencies to be rejected")
	}
	ok := serve(t, fakeReader{snapshot: Snapshot{Topics: []Topic{}, Trends: []Trend{}, Items: []Item{}}})
	if ok.Code != http.StatusOK {
		t.Fatalf("status = %d", ok.Code)
	}
	var body struct {
		Data map[string]json.RawMessage `json:"data"`
	}
	if err := json.Unmarshal(ok.Body.Bytes(), &body); err != nil || string(body.Data["topics"]) != "[]" || string(body.Data["updated_at"]) != "null" {
		t.Fatalf("body = %s", ok.Body.String())
	}
	if unavailable := serve(t, fakeReader{err: fmt.Errorf("x: %w", ErrDatabaseUnavailable)}); unavailable.Code != http.StatusServiceUnavailable {
		t.Fatalf("unavailable status = %d", unavailable.Code)
	}
	if failed := serve(t, fakeReader{err: errors.New("boom")}); failed.Code != http.StatusInternalServerError {
		t.Fatalf("failed status = %d", failed.Code)
	}
	handler, err := NewHandler(fakeReader{snapshot: Snapshot{Topics: []Topic{}, Trends: []Trend{}, Items: []Item{}}}, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatalf("handler: %v", err)
	}
	for _, tc := range []struct {
		devMode         bool
		backtestEnabled bool
		signedIn        bool
		status          int
	}{
		{false, false, false, http.StatusForbidden},
		{false, true, false, http.StatusForbidden},
		{false, true, true, http.StatusOK},
		{true, false, false, http.StatusOK},
	} {
		handler.devMode = tc.devMode
		handler.SetBacktestEnabled(tc.backtestEnabled)
		router := gin.New()
		if tc.signedIn {
			router.Use(func(c *gin.Context) {
				c.Set("auth.principal", &auth.Principal{Email: "admin@example.com", Role: auth.RoleAdmin, Kind: auth.KindUser})
				c.Next()
			})
		}
		if err := handler.RegisterRoutes(router.Group("/api/v1/admin/analytics")); err != nil {
			t.Fatalf("routes: %v", err)
		}
		recorder := httptest.NewRecorder()
		router.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, "/api/v1/admin/analytics/snapshot?namespace=series-a", nil))
		if recorder.Code != tc.status {
			t.Fatalf("case %+v: expected %d, got %d", tc, tc.status, recorder.Code)
		}
	}
}

// TestSnapshotReadsProcessorCollections seeds documents shaped like the Python worker writes them.
func TestSnapshotReadsProcessorCollections(t *testing.T) {
	database := queryDatabase(t)
	ctx := context.Background()
	t1 := time.Date(2026, 11, 4, 12, 0, 0, 0, time.UTC)
	t2, t3 := t1.Add(6*time.Hour), t1.Add(12*time.Hour)
	insert := func(collection string, documents ...any) {
		t.Helper()
		if _, err := database.Collection(collection).InsertMany(ctx, documents); err != nil {
			t.Fatalf("insert %s: %v", collection, err)
		}
	}
	insert("topics", bson.M{"_id": "topic-a", "namespace": nil, "name": "Giá vàng tăng", "subject": "vàng SJC", "matter": "giá vàng trong nước",
		"domain": "ECONOMY", "confirmed": true, "created_at": t1, "last_seen_at": t3, "size": int32(26), "clusters": int32(1),
		"representative_document_ids": bson.A{"doc-1"}, "sample_document_ids": bson.A{"doc-2", "doc-missing"}, "anchor_document_ids": bson.A{"doc-1"},
		"sources": bson.M{"news": int32(20), "tiktok": int32(6)}, "last_run_id": "run-3", "lifecycle_status": "ACTIVE",
		"facets": bson.A{bson.M{"id": "f1", "name": "Vàng miếng", "description": "Bài về vàng miếng", "summary": nil, "size": int32(20), "share": 0.8, "new_24h": int32(3),
			"last_seen_at": t2, "representative_document_ids": bson.A{"doc-7", "doc-missing"}}}, "facets_other_size": int32(5), "facets_state": bson.M{"off_topic_size": int32(1)},
		"dynamics": bson.M{"posts": int32(26), "first_post_at": t1, "windows": bson.A{bson.M{"start": t1, "posts": int32(4)}}},
		"events": bson.A{bson.M{"date": "2026-11-04", "text": "Giá SJC vượt 150 triệu.", "major": true, "first_seen_run_id": "run-1", "first_seen_at": t1},
			bson.M{"date": nil, "text": "Ngân hàng tăng bán vàng.", "major": false, "first_seen_run_id": "run-2", "first_seen_at": t2}},
		"analysis": bson.M{"summary": "Bài viết về giá vàng.", "entities": bson.A{"SJC"},
			"selected_posts": bson.A{bson.M{"document_id": "doc-2", "source": "news", "display_title": "Vàng lên"}, bson.M{"document_id": "doc-missing", "source": "news", "display_title": "x"}},
			"development":    "SJC vượt mốc mới", "marketing": bson.M{"stance": "CAUTIOUS", "rationale": "Giá biến động.", "actions": bson.A{"Theo dõi giá."}},
			"social_management": bson.M{"stance": "WATCH", "rationale": nil, "actions": nil}, "sentiment": "NEUTRAL", "risk": "MEDIUM", "risk_reason": "Tin giá chưa kiểm chứng.",
			"review_status": "OK", "model": "gpt-6-luna", "analyzed_at": t2}},
		bson.M{"_id": "topic-b", "namespace": nil, "name": "Bài đầu tiên", "created_at": t1, "last_seen_at": t1, "size": int32(5), "confirmed": false},
		bson.M{"_id": "topic-series", "namespace": "series-a", "name": "series topic", "created_at": t1, "last_seen_at": t2, "size": int32(9)})
	// 23:30 UTC on 03/11 is 04/11 in Asia/Ho_Chi_Minh.
	insert("topic_assignments",
		bson.M{"_id": "live:doc-1", "namespace": nil, "document_id": "doc-1", "content_item_id": "item-1", "topic_id": "topic-a", "source": "news", "evaluated_at": t3, "published_at": time.Date(2026, 11, 3, 10, 0, 0, 0, time.UTC)},
		bson.M{"_id": "live:doc-9", "namespace": nil, "document_id": "doc-9", "content_item_id": "item-9", "topic_id": "topic-a", "source": "news", "evaluated_at": t3, "published_at": time.Date(2026, 11, 3, 23, 30, 0, 0, time.UTC)},
		bson.M{"_id": "live:doc-8", "namespace": nil, "document_id": "doc-8", "content_item_id": "item-8", "topic_id": "topic-a", "source": "tiktok", "evaluated_at": t3, "published_at": time.Date(2026, 11, 4, 2, 0, 0, 0, time.UTC)},
		bson.M{"_id": "series-a:doc-1", "namespace": "series-a", "document_id": "doc-1", "content_item_id": "item-1", "topic_id": "topic-series", "source": "news", "evaluated_at": t3, "published_at": t1})
	observation := func(id, topic string, at time.Time, posts int, trend, status any) bson.M {
		return bson.M{"_id": id, "topic_id": topic, "namespace": nil, "run_id": id, "observed_at": at, "posts_24h": posts, "previous_posts_24h": 4,
			"channels_24h": 12, "sources_24h": bson.M{"news": posts}, "posts": 26, "down_sources": bson.M{"tiktok": "NO_CRAWL"},
			"trend_id": trend, "trend_status": status, "low_streak": 0, "opening": nil}
	}
	before := observation("o-1", "topic-a", t1, 20, nil, nil)
	before["opening"] = bson.M{"opens": false, "reason": "few_posts", "threshold": 40, "growth": nil}
	insert("topic_observations", observation("o-3", "topic-a", t3, 44, "trend-a", "FALLING"), before, observation("o-2", "topic-a", t2, 60, "trend-a", "RISING"),
		// A row of the pipeline before this one has other fields and must not read as zero posts.
		bson.M{"_id": "old", "topic_id": "topic-a", "observed_at": t1.Add(-time.Hour), "items": 9})
	insert("trends", bson.M{"_id": "trend-a", "namespace": nil, "topic_id": "topic-a", "status": "FALLING", "started_at": t2, "updated_at": t3, "observed_at": t3,
		"posts_24h": 44, "previous_posts_24h": 4, "channels_24h": 12, "sources_24h": bson.M{"news": 44}, "peak_posts": 60, "peak_at": t2, "low_streak": 0,
		"open_reason": "confirmed", "open_threshold": 40, "ended_at": nil, "end_reason": nil})
	insert("item_documents", bson.M{"_id": "doc-1", "content_item_id": "item-1"}, bson.M{"_id": "doc-2", "content_item_id": "item-1"}, bson.M{"_id": "doc-7", "content_item_id": "item-7"})
	insert("item_comments", bson.M{"_id": "item-1", "source": "news", "status": "SUCCESS", "items": bson.A{
		bson.M{"external_id": "c1", "text": "ít", "likes": 1}, bson.M{"external_id": "c2", "text": "nhiều", "likes": 9}}})
	insert("item_observations",
		bson.M{"content_item_id": "item-1", "source": "news", "url": "https://example.vn/a", "published_at": "2026-11-04T10:00:00Z",
			"collected_at": "2026-11-04T11:00:00Z", "content": bson.M{"title": "Giá vàng", "text": "cũ", "language": "vi"},
			"author": bson.M{"external_id": "example.vn", "display_name": nil}, "metrics": nil,
			"discovery": bson.M{"method": "rss", "scope": "seed", "target": "feed", "query": nil}},
		bson.M{"content_item_id": "item-1", "source": "news", "url": "https://example.vn/a", "published_at": "2026-11-04T10:00:00Z",
			"collected_at": "2026-11-04T13:00:00Z", "content": bson.M{"title": "Giá vàng tăng", "text": "mới", "language": "vi"},
			"author":    bson.M{"external_id": "example.vn", "display_name": "Example"},
			"metrics":   bson.M{"observed_at": "2026-11-04T13:00:00Z", "views": int64(10), "likes": nil, "comments": nil, "shares": nil},
			"discovery": bson.M{"method": "rss", "scope": "seed", "target": "feed", "query": nil}})

	repository, err := NewRepository(database)
	if err != nil {
		t.Fatalf("repository: %v", err)
	}
	snapshot, err := repository.Snapshot(ctx, "")
	if err != nil || len(snapshot.Topics) != 2 || len(snapshot.Trends) != 1 {
		t.Fatalf("snapshot: %+v (%v)", snapshot, err)
	}
	topic := snapshot.Topics[0]
	if topic.Name != "Giá vàng tăng" || *topic.Subject != "vàng SJC" || *topic.Matter != "giá vàng trong nước" || *topic.Domain != "ECONOMY" ||
		!topic.Confirmed || topic.Archived || *topic.LifecycleStatus != "ACTIVE" || topic.LastSeenAt != format(t3) {
		t.Fatalf("identity = %+v", topic)
	}
	if topic.Sources["news"] != 20 || len(topic.Daily) != 2 || topic.Daily[0].Date != "2026-11-03" || topic.Daily[0].Counts["news"] != 1 ||
		topic.Daily[1].Date != "2026-11-04" || topic.Daily[1].Counts["news"] != 1 || topic.Daily[1].Counts["tiktok"] != 1 {
		t.Fatalf("counts = %+v %+v", topic.Sources, topic.Daily)
	}
	// doc-1 and doc-2 belong to the same item; the unknown document is skipped.
	if one := []string{"item-1"}; !slices.Equal(topic.RepresentativeIDs, one) || !slices.Equal(topic.SampleIDs, one) || !slices.Equal(topic.AnchorIDs, one) {
		t.Fatalf("posts = %v %v %v", topic.RepresentativeIDs, topic.SampleIDs, topic.AnchorIDs)
	}
	analysis := topic.Analysis
	if analysis == nil || *analysis.Summary != "Bài viết về giá vàng." ||
		!slices.Equal(analysis.Entities, []string{"SJC"}) || *analysis.Development != "SJC vượt mốc mới" || *analysis.Sentiment != "NEUTRAL" ||
		*analysis.Risk != "MEDIUM" || *analysis.RiskReason != "Tin giá chưa kiểm chứng." || *analysis.ReviewStatus != "OK" || *analysis.Marketing.Stance != "CAUTIOUS" ||
		analysis.SocialManagement.Actions == nil || analysis.AnalyzedAt != format(t2) {
		t.Fatalf("analysis = %+v", analysis)
	}
	if posts := analysis.SelectedPosts; len(posts) != 1 || posts[0].ItemID != "item-1" || posts[0].DisplayTitle != "Vàng lên" {
		t.Fatalf("selected posts = %+v", posts)
	}
	// The list keeps the numbers of a part but leaves its posts to the topic page.
	if facets := topic.Facets; len(facets) != 1 || facets[0].Description != "Bài về vàng miếng" || facets[0].Summary != nil || facets[0].Size != 20 || facets[0].Share != 0.8 ||
		facets[0].New24h != 3 || *facets[0].LastSeenAt != format(t2) || len(facets[0].RepresentativeIDs) != 0 || topic.FacetsOtherSize != 5 || topic.FacetsOffTopicSize != 1 {
		t.Fatalf("facets = %+v", facets)
	}
	if detail, err := repository.snapshot(ctx, "", "topic-a", ""); err != nil || !slices.Equal(detail.Topics[0].Facets[0].RepresentativeIDs, []string{"item-7"}) {
		t.Fatalf("facet posts = %+v, %v", detail.Topics, err)
	}
	if other := snapshot.Topics[1]; other.Facets == nil || len(other.Facets) != 0 {
		t.Fatalf("a topic without parts must give an empty list: %+v", other.Facets)
	}
	if events := topic.Events; len(events) != 2 || *events[0].Date != "2026-11-04" || !events[0].Major || events[0].FirstSeenAt != format(t1) || events[1].Date != nil {
		t.Fatalf("events = %+v", events)
	}
	if topic.Dynamics["first_post_at"] != format(t1) || topic.Dynamics["windows"].([]any)[0].(map[string]any)["start"] != format(t1) {
		t.Fatalf("nested datetimes must be formatted: %+v", topic.Dynamics)
	}
	if comments := topic.TopComments; len(comments) != 2 || comments[0].ID != "c2" || comments[0].URL != "https://example.vn/a" {
		t.Fatalf("comments = %+v", comments)
	}
	observations := topic.Observations
	if len(observations) != 3 || observations[0].ID != "o-1" || observations[0].Opening.Reason != "few_posts" || observations[0].TrendID != nil ||
		observations[1].Posts24h != 60 || *observations[1].TrendStatus != "RISING" || observations[2].DownSources["tiktok"] != "NO_CRAWL" {
		t.Fatalf("observations = %+v", observations)
	}
	trend := snapshot.Trends[0]
	if trend.Name != "Giá vàng tăng" || *trend.Summary != "Bài viết về giá vàng." || *trend.Domain != "ECONOMY" || *trend.Sentiment != "NEUTRAL" ||
		trend.Status != "FALLING" || trend.StartedAt != format(t2) || trend.EndedAt != nil || trend.Posts24h != 44 || trend.PeakPosts != 60 ||
		*trend.PeakAt != format(t2) || *trend.OpenReason != "confirmed" || *trend.OpenThreshold != 40 {
		t.Fatalf("trend = %+v", trend)
	}
	if len(trend.Observations) != 2 || trend.Observations[0].ID != "o-2" {
		t.Fatalf("a trend shows only the runs it was open in: %+v", trend.Observations)
	}
	if bare := snapshot.Topics[1]; bare.Analysis != nil || bare.Subject != nil || bare.Confirmed || bare.Events == nil || bare.Observations == nil ||
		bare.Sources == nil || bare.Daily == nil || bare.TopComments == nil {
		t.Fatalf("undescribed topic = %+v", bare)
	}
	item := snapshot.Items[0]
	if *item.Title != "Giá vàng tăng" || item.Author != "Example" || len(item.Observations) != 1 || *item.TopicID != "topic-a" {
		t.Fatalf("item = %+v", item)
	}
	if snapshot.UpdatedAt == nil || *snapshot.UpdatedAt != format(t3) {
		t.Fatalf("updated_at = %v", snapshot.UpdatedAt)
	}
	series, err := repository.Snapshot(ctx, "series-a")
	if err != nil || len(series.Topics) != 1 || series.Topics[0].ID != "topic-series" || len(series.Trends) != 0 {
		t.Fatalf("series snapshot = %+v (%v)", series.Topics, err)
	}
	if detail, err := repository.ItemDetail(ctx, "item-1", "series-a"); err != nil || detail.TopicName == nil || *detail.TopicName != "series topic" {
		t.Fatalf("an item belongs to one topic per namespace: %+v (%v)", detail, err)
	}

	// The analysis history lists one topic's analyses oldest first, with the time formatted.
	insert("topic_analyses",
		bson.M{"_id": "topic-a:run-2", "topic_id": "topic-a", "run_id": "run-2", "evaluated_at": t2, "reason": "members changed",
			"member_count": int32(26), "name": "Giá vàng tăng", "summary": "mới", "sentiment": "NEUTRAL", "risk": "MEDIUM", "model": "gpt-6-luna"},
		bson.M{"_id": "topic-a:run-1", "topic_id": "topic-a", "run_id": "run-1", "evaluated_at": t1, "reason": "new",
			"member_count": int32(20), "name": "Giá vàng tăng", "domain": "ECONOMY", "model": "gpt-6-luna"},
		bson.M{"_id": "topic-b:run-2", "topic_id": "topic-b", "run_id": "run-2", "evaluated_at": t2, "reason": "new", "member_count": int32(5)})
	history, err := repository.ListTopicAnalyses(ctx, "topic-a")
	if err != nil {
		t.Fatalf("list topic analyses: %v", err)
	}
	if len(history) != 2 || history[0].RunID != "run-1" || history[0].EvaluatedAt != format(t1) || *history[0].Domain != "ECONOMY" ||
		history[1].Reason != "members changed" || *history[1].Risk != "MEDIUM" || history[1].MemberCount != 26 {
		t.Fatalf("topic analyses = %+v", history)
	}
	if none, err := repository.ListTopicAnalyses(ctx, "missing"); err != nil || none == nil || len(none) != 0 {
		t.Fatalf("missing topic analyses = %v, %v", none, err)
	}
}

// request sends one request to a router built around store and returns the recorder.
func request(t *testing.T, store Store, method, path, body string) *httptest.ResponseRecorder {
	t.Helper()
	gin.SetMode(gin.TestMode)
	handler, err := NewHandler(store, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatalf("handler: %v", err)
	}
	router := gin.New()
	if err := handler.RegisterRoutes(router.Group("/api/v1/admin/analytics")); err != nil {
		t.Fatalf("routes: %v", err)
	}
	var reader io.Reader
	if body != "" {
		reader = strings.NewReader(body)
	}
	recorder := httptest.NewRecorder()
	router.ServeHTTP(recorder, httptest.NewRequest(method, path, reader))
	return recorder
}

// errorCode extracts `error.code` from an error envelope.
func errorCode(t *testing.T, recorder *httptest.ResponseRecorder) string {
	t.Helper()
	var body struct {
		Error struct {
			Code string `json:"code"`
		} `json:"error"`
	}
	if err := json.Unmarshal(recorder.Body.Bytes(), &body); err != nil {
		t.Fatalf("decode error body %s: %v", recorder.Body.String(), err)
	}
	return body.Error.Code
}

// TestManualActionHandlers covers validation and error mapping of every manual action route.
func TestManualActionHandlers(t *testing.T) {
	longNote := `"` + strings.Repeat("ạ", MaxActionNoteRunes+1) + `"`
	maxNote := `"` + strings.Repeat("ạ", MaxActionNoteRunes) + `"`
	for _, tc := range []struct {
		name   string
		store  fakeReader
		method string
		path   string
		body   string
		status int
		code   string
	}{
		{"hide", fakeReader{}, http.MethodPost, "/topics/t/hide", `{"reason":"spam","note":` + maxNote + `}`, http.StatusOK, ""},
		{"hide without note", fakeReader{}, http.MethodPost, "/topics/t/hide", `{"reason":"OTHER"}`, http.StatusOK, ""},
		{"hide missing reason", fakeReader{}, http.MethodPost, "/topics/t/hide", `{}`, http.StatusUnprocessableEntity, "VALIDATION_FAILED"},
		{"hide unknown reason", fakeReader{}, http.MethodPost, "/topics/t/hide", `{"reason":"BORING"}`, http.StatusUnprocessableEntity, "VALIDATION_FAILED"},
		{"hide long note", fakeReader{}, http.MethodPost, "/topics/t/hide", `{"reason":"SPAM","note":` + longNote + `}`, http.StatusUnprocessableEntity, "VALIDATION_FAILED"},
		{"hide unknown field", fakeReader{}, http.MethodPost, "/topics/t/hide", `{"reason":"SPAM","by":"x"}`, http.StatusBadRequest, "MALFORMED_REQUEST"},
		{"hide no body", fakeReader{}, http.MethodPost, "/topics/t/hide", "", http.StatusBadRequest, "MALFORMED_REQUEST"},
		{"hide missing topic", fakeReader{err: ErrTopicNotFound}, http.MethodPost, "/topics/t/hide", `{"reason":"SPAM"}`, http.StatusNotFound, "TOPIC_NOT_FOUND"},
		{"hide database down", fakeReader{err: fmt.Errorf("x: %w", ErrDatabaseUnavailable)}, http.MethodPost, "/topics/t/hide", `{"reason":"SPAM"}`, http.StatusServiceUnavailable, "DATABASE_UNAVAILABLE"},
		{"unhide", fakeReader{}, http.MethodPost, "/topics/t/unhide", "", http.StatusOK, ""},
		{"unhide visible topic", fakeReader{err: ErrActionConflict}, http.MethodPost, "/topics/t/unhide", "", http.StatusConflict, "ANALYTICS_ACTION_CONFLICT"},
		{"unhide missing topic", fakeReader{err: ErrTopicNotFound}, http.MethodPost, "/topics/t/unhide", "", http.StatusNotFound, "TOPIC_NOT_FOUND"},
		{"dismiss", fakeReader{}, http.MethodPost, "/trends/r/dismiss", `{"reason":"FALSE_ALARM","note":"noise"}`, http.StatusOK, ""},
		{"dismiss hide reason", fakeReader{}, http.MethodPost, "/trends/r/dismiss", `{"reason":"SPAM"}`, http.StatusUnprocessableEntity, "VALIDATION_FAILED"},
		{"dismiss ended trend", fakeReader{err: ErrActionConflict}, http.MethodPost, "/trends/r/dismiss", `{"reason":"DUPLICATE"}`, http.StatusConflict, "ANALYTICS_ACTION_CONFLICT"},
		{"dismiss missing trend", fakeReader{err: ErrTrendNotFound}, http.MethodPost, "/trends/r/dismiss", `{"reason":"NOT_AN_EVENT"}`, http.StatusNotFound, "TREND_NOT_FOUND"},
		{"restore", fakeReader{}, http.MethodPost, "/trends/r/restore", "", http.StatusOK, ""},
		{"restore undismissed", fakeReader{err: ErrActionConflict}, http.MethodPost, "/trends/r/restore", "", http.StatusConflict, "ANALYTICS_ACTION_CONFLICT"},
		{"restore failure", fakeReader{err: errors.New("boom")}, http.MethodPost, "/trends/r/restore", "", http.StatusInternalServerError, "INTERNAL_SERVER_ERROR"},
		{"label", fakeReader{}, http.MethodPut, "/trends/r/label", `{"value":"CONFIRMED","note":"real"}`, http.StatusOK, ""},
		{"clear label", fakeReader{}, http.MethodPut, "/trends/r/label", `{"value":null}`, http.StatusOK, ""},
		{"label unknown value", fakeReader{}, http.MethodPut, "/trends/r/label", `{"value":"MAYBE"}`, http.StatusUnprocessableEntity, "VALIDATION_FAILED"},
		{"label two objects", fakeReader{}, http.MethodPut, "/trends/r/label", `{"value":null}{}`, http.StatusBadRequest, "MALFORMED_REQUEST"},
		{"label missing trend", fakeReader{err: ErrTrendNotFound}, http.MethodPut, "/trends/r/label", `{"value":"FALSE_ALARM"}`, http.StatusNotFound, "TREND_NOT_FOUND"},
		{"set domain", fakeReader{}, http.MethodPatch, "/topics/t/domain", `{"domain":" drama "}`, http.StatusOK, ""},
		{"clear domain", fakeReader{}, http.MethodPatch, "/topics/t/domain", `{"domain":null}`, http.StatusOK, ""},
		{"domain unknown value", fakeReader{}, http.MethodPatch, "/topics/t/domain", `{"domain":"SHOWBIZ"}`, http.StatusUnprocessableEntity, "VALIDATION_FAILED"},
		{"domain category value", fakeReader{}, http.MethodPatch, "/topics/t/domain", `{"domain":"EVENT"}`, http.StatusUnprocessableEntity, "VALIDATION_FAILED"},
		{"retired category route", fakeReader{}, http.MethodPatch, "/topics/t/category", `{"category":"EVENT"}`, http.StatusNotFound, ""},
		{"domain unknown field", fakeReader{}, http.MethodPatch, "/topics/t/domain", `{"category":"EVENT"}`, http.StatusBadRequest, "MALFORMED_REQUEST"},
		{"domain missing topic", fakeReader{err: ErrTopicNotFound}, http.MethodPatch, "/topics/t/domain", `{"domain":"NEWS"}`, http.StatusNotFound, "TOPIC_NOT_FOUND"},
		{"domain database down", fakeReader{err: fmt.Errorf("x: %w", ErrDatabaseUnavailable)}, http.MethodPatch, "/topics/t/domain", `{"domain":"NEWS"}`, http.StatusServiceUnavailable, "DATABASE_UNAVAILABLE"},
		{"actions", fakeReader{}, http.MethodGet, "/actions?subject_id=t", "", http.StatusOK, ""},
		{"actions database down", fakeReader{err: fmt.Errorf("x: %w", ErrDatabaseUnavailable)}, http.MethodGet, "/actions", "", http.StatusServiceUnavailable, "DATABASE_UNAVAILABLE"},
		{"topic analyses", fakeReader{}, http.MethodGet, "/topics/t/analyses", "", http.StatusOK, ""},
		{"topic analyses database down", fakeReader{err: fmt.Errorf("x: %w", ErrDatabaseUnavailable)}, http.MethodGet, "/topics/t/analyses", "", http.StatusServiceUnavailable, "DATABASE_UNAVAILABLE"},
		{"labels csv failure", fakeReader{err: errors.New("boom")}, http.MethodGet, "/trend-labels.csv", "", http.StatusInternalServerError, "INTERNAL_SERVER_ERROR"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			recorder := request(t, tc.store, tc.method, "/api/v1/admin/analytics"+tc.path, tc.body)
			if recorder.Code != tc.status {
				t.Fatalf("status = %d, want %d, body = %s", recorder.Code, tc.status, recorder.Body.String())
			}
			if tc.code != "" && errorCode(t, recorder) != tc.code {
				t.Fatalf("code = %s, want %s", errorCode(t, recorder), tc.code)
			}
		})
	}

	hidden := request(t, fakeReader{}, http.MethodPost, "/api/v1/admin/analytics/topics/t/hide", `{"reason":" out_of_scope ","note":"  off topic  "}`)
	var hideBody struct {
		Data TopicHiddenUpdate `json:"data"`
	}
	if err := json.Unmarshal(hidden.Body.Bytes(), &hideBody); err != nil || hideBody.Data.TopicID != "t" || hideBody.Data.Hidden == nil ||
		hideBody.Data.Hidden.Reason != HideReasonOutOfScope || hideBody.Data.Hidden.Note != "off topic" {
		t.Fatalf("hide body = %s", hidden.Body.String())
	}
	domainSet := request(t, fakeReader{}, http.MethodPatch, "/api/v1/admin/analytics/topics/t/domain", `{"domain":"drama"}`)
	var domainBody struct {
		Data TopicDomainUpdate `json:"data"`
	}
	if err := json.Unmarshal(domainSet.Body.Bytes(), &domainBody); err != nil || domainBody.Data.TopicID != "t" || domainBody.Data.DomainOverride == nil ||
		domainBody.Data.DomainOverride.Value != TopicDomainDrama {
		t.Fatalf("domain body = %s", domainSet.Body.String())
	}
	if unhidden := request(t, fakeReader{}, http.MethodPost, "/api/v1/admin/analytics/topics/t/unhide", ""); !strings.Contains(unhidden.Body.String(), `"hidden":null`) {
		t.Fatalf("unhide body = %s", unhidden.Body.String())
	}
	if cleared := request(t, fakeReader{}, http.MethodPut, "/api/v1/admin/analytics/trends/r/label", `{"value":null}`); !strings.Contains(cleared.Body.String(), `"label":null`) {
		t.Fatalf("clear label body = %s", cleared.Body.String())
	}
	if actions := request(t, fakeReader{}, http.MethodGet, "/api/v1/admin/analytics/actions", ""); !strings.Contains(actions.Body.String(), `"data":[]`) {
		t.Fatalf("actions body = %s", actions.Body.String())
	}

	labels := fakeReader{labels: []TrendLabelRow{{TrendID: "r", TopicID: "t", Title: "giá vàng, \"SJC\"", Status: "RISING", Label: TrendLabelConfirmed,
		Note: "real, big", LabelledAt: "2026-11-23T00:00:00Z", Namespace: ""}}}
	exported := request(t, labels, http.MethodGet, "/api/v1/admin/analytics/trend-labels.csv", "")
	if exported.Code != http.StatusOK || !strings.HasPrefix(exported.Header().Get("Content-Type"), "text/csv") {
		t.Fatalf("csv status = %d, content type = %s", exported.Code, exported.Header().Get("Content-Type"))
	}
	want := "trend_id,topic_id,title,status,label,note,labelled_at,namespace\nr,t,\"giá vàng, \"\"SJC\"\"\",RISING,CONFIRMED,\"real, big\",2026-11-23T00:00:00Z,\n"
	if exported.Body.String() != want {
		t.Fatalf("csv = %q", exported.Body.String())
	}
}

// TestManualActionsPersistState runs every manual action against MongoDB and checks state, snapshot and history.
func TestManualActionsPersistState(t *testing.T) {
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	ctx := context.Background()
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatalf("connect: %v", err)
	}
	database := client.Database(fmt.Sprintf("analytics_actions_test_%d", time.Now().UnixNano()))
	t.Cleanup(func() { _ = database.Drop(ctx); _ = client.Disconnect(ctx) })
	if err := EnsureIndexes(ctx, database); err != nil {
		t.Fatalf("indexes: %v", err)
	}
	if err := EnsureIndexes(ctx, database); err != nil {
		t.Fatalf("indexes rerun: %v", err)
	}
	specs, err := database.Collection(ManualActionsCollection).Indexes().ListSpecifications(ctx)
	if err != nil || !slices.ContainsFunc(specs, func(s mongo.IndexSpecification) bool { return s.Name == "manual_action_subject_at" }) {
		t.Fatalf("indexes = %+v (%v)", specs, err)
	}
	base := time.Date(2026, 11, 23, 8, 0, 0, 0, time.UTC)
	insert := func(collection string, documents ...any) {
		if _, err := database.Collection(collection).InsertMany(ctx, documents); err != nil {
			t.Fatalf("insert %s: %v", collection, err)
		}
	}
	insert("topics", bson.M{"_id": "topic-x", "name": "x", "created_at": base, "last_seen_at": base, "size": int32(3), "namespace": nil})
	insert("trends",
		bson.M{"_id": "trend-x", "topic_id": "topic-x", "status": "RISING", "started_at": base, "updated_at": base},
		bson.M{"_id": "trend-ended", "topic_id": "topic-x", "status": "ENDED", "started_at": base, "updated_at": base},
		bson.M{"_id": "trend-series", "topic_id": "topic-s", "status": "FALLING", "started_at": base, "updated_at": base, "namespace": "series-a"})
	repository, err := NewRepository(database)
	if err != nil {
		t.Fatalf("repository: %v", err)
	}
	tick := 0
	repository.now = func() time.Time { tick++; return base.Add(time.Duration(tick) * time.Minute) }

	// Topic actions.
	if _, err := repository.HideTopic(ctx, "missing", HideReasonSpam, ""); !errors.Is(err, ErrTopicNotFound) {
		t.Fatalf("hide missing = %v", err)
	}
	if _, err := repository.HideTopic(ctx, "topic-x", "BORING", ""); !errors.Is(err, ErrInvalidActionValue) {
		t.Fatalf("hide invalid = %v", err)
	}
	if _, err := repository.HideTopic(ctx, "topic-x", HideReasonSpam, "ads"); err != nil {
		t.Fatalf("hide: %v", err)
	}
	hidden, err := repository.HideTopic(ctx, "topic-x", HideReasonDuplicate, "same as y")
	if err != nil || hidden.Reason != HideReasonDuplicate || hidden.At != "2026-11-23T08:03:00Z" {
		t.Fatalf("hide again = %+v (%v)", hidden, err)
	}
	snapshot, err := repository.Snapshot(ctx, "")
	if err != nil || len(snapshot.Topics) != 1 || snapshot.Topics[0].Hidden == nil || snapshot.Topics[0].Hidden.Note != "same as y" {
		t.Fatalf("hidden topic must stay in the snapshot: %+v (%v)", snapshot.Topics, err)
	}
	if err := repository.UnhideTopic(ctx, "topic-x"); err != nil {
		t.Fatalf("unhide: %v", err)
	}
	if err := repository.UnhideTopic(ctx, "topic-x"); !errors.Is(err, ErrActionConflict) {
		t.Fatalf("unhide visible = %v", err)
	}
	if err := repository.UnhideTopic(ctx, "missing"); !errors.Is(err, ErrTopicNotFound) {
		t.Fatalf("unhide missing = %v", err)
	}
	drama, invalidDomain := TopicDomainDrama, TopicDomain("SHOWBIZ")
	if _, err := repository.SetTopicDomain(ctx, "topic-x", &invalidDomain); !errors.Is(err, ErrInvalidTopicDomain) {
		t.Fatalf("set invalid domain = %v", err)
	}
	if _, err := repository.SetTopicDomain(ctx, "missing", &drama); !errors.Is(err, ErrTopicNotFound) {
		t.Fatalf("set domain missing = %v", err)
	}
	var beforeDomain bson.M
	if err := database.Collection("topics").FindOne(ctx, bson.M{"_id": "topic-x"}).Decode(&beforeDomain); err != nil {
		t.Fatalf("read topic: %v", err)
	}
	domainOverride, err := repository.SetTopicDomain(ctx, "topic-x", &drama)
	if err != nil || domainOverride == nil || domainOverride.Value != TopicDomainDrama {
		t.Fatalf("set domain = %+v (%v)", domainOverride, err)
	}
	snapshot, err = repository.Snapshot(ctx, "")
	if err != nil || snapshot.Topics[0].DomainOverride == nil || snapshot.Topics[0].DomainOverride.Value != TopicDomainDrama {
		t.Fatalf("domain override in snapshot = %+v (%v)", snapshot.Topics, err)
	}
	var afterDomain bson.M
	if err := database.Collection("topics").FindOne(ctx, bson.M{"_id": "topic-x"}).Decode(&afterDomain); err != nil {
		t.Fatalf("read topic: %v", err)
	}
	delete(afterDomain, "domain_override")
	if !reflect.DeepEqual(afterDomain, beforeDomain) {
		t.Fatalf("set domain changed other fields: %v -> %v", beforeDomain, afterDomain)
	}
	if _, err := repository.SetTopicDomain(ctx, "topic-x", nil); err != nil {
		t.Fatalf("clear domain: %v", err)
	}

	// Trend dismissal and restore.
	if _, err := repository.DismissTrend(ctx, "trend-ended", DismissReasonFalseAlarm, ""); !errors.Is(err, ErrActionConflict) {
		t.Fatalf("dismiss ended = %v", err)
	}
	if _, err := repository.DismissTrend(ctx, "missing", DismissReasonFalseAlarm, ""); !errors.Is(err, ErrTrendNotFound) {
		t.Fatalf("dismiss missing = %v", err)
	}
	dismissed, err := repository.DismissTrend(ctx, "trend-x", DismissReasonNotAnEvent, "chit-chat")
	if err != nil || dismissed.Status != TrendStatusDismissed || dismissed.Dismissal == nil || dismissed.Dismissal.StatusBefore != "RISING" ||
		dismissed.TrendBlockedUntil == nil || *dismissed.TrendBlockedUntil != "2026-11-30T08:08:00Z" || dismissed.TopicID != "topic-x" {
		t.Fatalf("dismiss = %+v (%v)", dismissed, err)
	}
	var storedTopicDoc bson.M
	if err := database.Collection("topics").FindOne(ctx, bson.M{"_id": "topic-x"}).Decode(&storedTopicDoc); err != nil {
		t.Fatalf("read topic: %v", err)
	}
	if blocked, ok := storedTopicDoc["trend_blocked_until"].(bson.DateTime); !ok || !blocked.Time().Equal(base.Add(8*time.Minute+TrendBlockDuration)) {
		t.Fatalf("trend_blocked_until = %v", storedTopicDoc["trend_blocked_until"])
	}
	if _, err := repository.DismissTrend(ctx, "trend-x", DismissReasonDuplicate, ""); !errors.Is(err, ErrActionConflict) {
		t.Fatalf("dismiss twice = %v", err)
	}
	snapshot, err = repository.Snapshot(ctx, "")
	if err != nil {
		t.Fatalf("snapshot: %v", err)
	}
	trendIndex := slices.IndexFunc(snapshot.Trends, func(trend Trend) bool { return trend.ID == "trend-x" })
	if trendIndex < 0 || snapshot.Trends[trendIndex].Status != TrendStatusDismissed || snapshot.Trends[trendIndex].DismissedBy == nil ||
		snapshot.Trends[trendIndex].Dismissal == nil || snapshot.Trends[trendIndex].Dismissal.Reason != DismissReasonNotAnEvent {
		t.Fatalf("dismissed trend must stay in the snapshot: %+v", snapshot.Trends)
	}
	if _, err := repository.RestoreTrend(ctx, "trend-ended"); !errors.Is(err, ErrActionConflict) {
		t.Fatalf("restore undismissed = %v", err)
	}
	restored, err := repository.RestoreTrend(ctx, "trend-x")
	if err != nil || restored.Status != "RISING" || restored.Dismissal != nil || restored.TrendBlockedUntil != nil {
		t.Fatalf("restore = %+v (%v)", restored, err)
	}
	var storedTrendDoc bson.M
	if err := database.Collection("trends").FindOne(ctx, bson.M{"_id": "trend-x"}).Decode(&storedTrendDoc); err != nil {
		t.Fatalf("read trend: %v", err)
	}
	if _, has := storedTrendDoc["dismissal"]; has || storedTrendDoc["status"] != "RISING" || storedTrendDoc["dismissed_by"] != nil {
		t.Fatalf("restored trend = %v", storedTrendDoc)
	}
	storedTopicDoc = bson.M{}
	if err := database.Collection("topics").FindOne(ctx, bson.M{"_id": "topic-x"}).Decode(&storedTopicDoc); err != nil {
		t.Fatalf("read topic: %v", err)
	}
	if _, has := storedTopicDoc["trend_blocked_until"]; has {
		t.Fatalf("restore must clear trend_blocked_until: %v", storedTopicDoc)
	}
	if _, err := repository.RestoreTrend(ctx, "trend-x"); !errors.Is(err, ErrActionConflict) {
		t.Fatalf("restore twice = %v", err)
	}

	// Labels and the CSV export across namespaces.
	confirmed, falseAlarm := TrendLabelConfirmed, TrendLabelFalseAlarm
	if _, err := repository.SetTrendLabel(ctx, "missing", &confirmed, ""); !errors.Is(err, ErrTrendNotFound) {
		t.Fatalf("label missing = %v", err)
	}
	label, err := repository.SetTrendLabel(ctx, "trend-x", &confirmed, "real")
	if err != nil || label.Value != TrendLabelConfirmed || label.Note != "real" {
		t.Fatalf("label = %+v (%v)", label, err)
	}
	if _, err := repository.SetTrendLabel(ctx, "trend-series", &falseAlarm, ""); err != nil {
		t.Fatalf("label series: %v", err)
	}
	rows, err := repository.TrendLabels(ctx)
	if err != nil || len(rows) != 2 || rows[0].TrendID != "trend-x" || rows[0].Namespace != "" || rows[0].Label != TrendLabelConfirmed ||
		rows[1].Namespace != "series-a" || rows[1].Label != TrendLabelFalseAlarm || rows[1].TopicID != "topic-s" {
		t.Fatalf("label rows = %+v (%v)", rows, err)
	}
	if cleared, err := repository.SetTrendLabel(ctx, "trend-x", nil, ""); err != nil || cleared != nil {
		t.Fatalf("clear label = %+v (%v)", cleared, err)
	}
	storedTrendDoc = bson.M{}
	if err := database.Collection("trends").FindOne(ctx, bson.M{"_id": "trend-x"}).Decode(&storedTrendDoc); err != nil {
		t.Fatalf("read trend: %v", err)
	}
	if value, has := storedTrendDoc["label"]; !has || value != nil {
		t.Fatalf("cleared label must be null: %v", storedTrendDoc)
	}
	if rows, err := repository.TrendLabels(ctx); err != nil || len(rows) != 1 {
		t.Fatalf("label rows after clear = %+v (%v)", rows, err)
	}

	// History: newest first, scoped by subject, with before/after.
	topicActions, err := repository.ListActions(ctx, "topic-x")
	if err != nil {
		t.Fatalf("topic actions: %v", err)
	}
	kinds := func(actions []ManualAction) []ActionKind {
		result := []ActionKind{}
		for _, action := range actions {
			result = append(result, action.Action)
		}
		return result
	}
	if want := []ActionKind{ActionSetDomain, ActionSetDomain, ActionUnhide, ActionHide, ActionHide}; !slices.Equal(kinds(topicActions), want) {
		t.Fatalf("topic actions = %v", kinds(topicActions))
	}
	if cleared := topicActions[0]; cleared.Before["domain_override"] != "DRAMA" || cleared.After["domain_override"] != nil {
		t.Fatalf("clear domain action = %+v", cleared)
	}
	if set := topicActions[1]; set.Before["domain_override"] != nil || set.After["domain_override"] != "DRAMA" {
		t.Fatalf("set domain action = %+v", set)
	}
	topicActions = topicActions[2:]
	if first := topicActions[2]; first.Subject != ActionSubjectTopic || first.Reason == nil || *first.Reason != "SPAM" || first.Note != "ads" ||
		first.Before["hidden"] != nil || first.After["hidden"].(map[string]any)["reason"] != "SPAM" || len(first.ID) != 36 {
		t.Fatalf("first hide = %+v", first)
	}
	if second := topicActions[1]; second.Before["hidden"].(map[string]any)["reason"] != "SPAM" || second.Before["hidden"].(map[string]any)["at"] != "2026-11-23T08:02:00Z" {
		t.Fatalf("second hide before = %+v", second.Before)
	}
	trendActions, err := repository.ListActions(ctx, "trend-x")
	if err != nil {
		t.Fatalf("trend actions: %v", err)
	}
	if want := []ActionKind{ActionLabel, ActionLabel, ActionRestore, ActionDismiss}; !slices.Equal(kinds(trendActions), want) {
		t.Fatalf("trend actions = %v", kinds(trendActions))
	}
	dismiss := trendActions[3]
	if dismiss.Before["status"] != "RISING" || dismiss.After["status"] != TrendStatusDismissed || dismiss.After["dismissed_by"] != DismissedByUser ||
		dismiss.After["trend_blocked_until"] != "2026-11-30T08:08:00Z" || dismiss.Before["trend_blocked_until"] != nil ||
		dismiss.After["dismissal"].(map[string]any)["status_before"] != "RISING" {
		t.Fatalf("dismiss action = %+v", dismiss)
	}
	if restore := trendActions[2]; restore.After["status"] != "RISING" || restore.Before["trend_blocked_until"] != "2026-11-30T08:08:00Z" || restore.After["dismissal"] != nil {
		t.Fatalf("restore action = %+v", restore)
	}
	if latest := trendActions[0]; latest.Before["label"].(map[string]any)["value"] != "CONFIRMED" || latest.After["label"] != nil {
		t.Fatalf("clear label action = %+v", latest)
	}
	all, err := repository.ListActions(ctx, "")
	if err != nil || len(all) != 10 {
		t.Fatalf("all actions = %d (%v)", len(all), err)
	}

	// The HTTP layer over the real repository: CSV export and the history route.
	exported := request(t, repository, http.MethodGet, "/api/v1/admin/analytics/trend-labels.csv", "")
	if exported.Code != http.StatusOK || !strings.Contains(exported.Body.String(), "trend-series,topic-s,,FALLING,FALSE_ALARM,,") ||
		!strings.HasSuffix(exported.Body.String(), ",series-a\n") {
		t.Fatalf("csv = %d %q", exported.Code, exported.Body.String())
	}
	history := request(t, repository, http.MethodGet, "/api/v1/admin/analytics/actions?subject_id=trend-series", "")
	var historyBody struct {
		Data []ManualAction `json:"data"`
	}
	if err := json.Unmarshal(history.Body.Bytes(), &historyBody); err != nil || len(historyBody.Data) != 1 || historyBody.Data[0].Action != ActionLabel {
		t.Fatalf("history = %s", history.Body.String())
	}
	if conflict := request(t, repository, http.MethodPost, "/api/v1/admin/analytics/trends/trend-ended/dismiss", `{"reason":"OTHER"}`); conflict.Code != http.StatusConflict {
		t.Fatalf("dismiss ended over HTTP = %d", conflict.Code)
	}
}
