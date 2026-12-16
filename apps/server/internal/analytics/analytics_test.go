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

func (f fakeReader) SetTopicCategory(context.Context, string, *TopicCategory) (*TopicCategoryOverride, error) {
	return nil, f.err
}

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

func (f fakeReader) ListTrendAnalyses(context.Context, string) ([]TrendAnalysisRecord, error) {
	return []TrendAnalysisRecord{}, f.err
}

func (f fakeReader) TrendLabels(context.Context) ([]TrendLabelRow, error) { return f.labels, f.err }
func (f fakeReader) Rename(_ context.Context, _ ActionSubject, id string, value *string) (NameUpdate, error) {
	return NameUpdate{ID: id, Override: value}, f.err
}
func (f fakeReader) RequestReanalysis(_ context.Context, _ ActionSubject, id string) (ReanalysisUpdate, error) {
	return ReanalysisUpdate{ID: id, RequestedAt: "2026-11-23T10:00:00Z"}, f.err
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
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	ctx := context.Background()
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatalf("connect: %v", err)
	}
	database := client.Database(fmt.Sprintf("analytics_test_%d", time.Now().UnixNano()))
	t.Cleanup(func() { _ = database.Drop(ctx); _ = client.Disconnect(ctx) })
	t1 := time.Date(2026, 11, 4, 12, 0, 0, 0, time.UTC)
	t2 := t1.Add(6 * time.Hour)
	insert := func(collection string, documents ...any) {
		if _, err := database.Collection(collection).InsertMany(ctx, documents); err != nil {
			t.Fatalf("insert %s: %v", collection, err)
		}
	}
	insert("topics", bson.M{"_id": "topic-a", "name": "vàng, giá", "created_at": t1, "last_seen_at": t2, "size": int32(26),
		"keywords": bson.A{bson.M{"term": "vàng", "weight": 0.5}}, "representative_document_ids": bson.A{"doc-1"},
		"sample_document_ids": bson.A{"doc-2", "doc-missing"}, "sources": bson.M{"news": int32(20), "tiktok": int32(6)}, "last_run_id": "run-2",
		"lifecycle_status": "ACTIVE", "joined_clusters": int32(1),
		"analysis": bson.M{"name": "Giá vàng tăng", "summary": "Bài viết về giá vàng.", "key_points": bson.A{"Giá SJC tăng mạnh."},
			"coherence": "MIXED", "coherence_probabilities": bson.M{"COHERENT": 0.3, "MIXED": 0.6, "INCOHERENT": 0.1}, "scope": "EVENT", "flagged": false,
			"domain": "ECONOMY", "domain_probabilities": bson.M{"ECONOMY": 0.9, "NEWS": 0.1},
			"model": "gpt-6-luna", "analyzed_at": t2, "description_status": "OK"}},
		bson.M{"_id": "topic-b", "name": "có, mình", "created_at": t1, "last_seen_at": t1, "size": int32(5), "keywords": bson.A{},
			"last_run_id": "run-2", "analysis": nil, "namespace": nil},
		bson.M{"_id": "topic-series", "name": "series topic", "created_at": t1, "last_seen_at": t2, "size": int32(9), "keywords": bson.A{},
			"last_run_id": "run-s", "analysis": nil, "namespace": "series-a"})
	// 23:30 UTC on 03/11 is 04/11 in Asia/Ho_Chi_Minh; run-1 rows are an older membership and must be ignored.
	insert("topic_assignments",
		bson.M{"_id": "a1", "run_id": "run-2", "topic_id": "topic-a", "source": "news", "published_at": time.Date(2026, 11, 3, 10, 0, 0, 0, time.UTC)},
		bson.M{"_id": "a2", "run_id": "run-2", "topic_id": "topic-a", "source": "news", "published_at": time.Date(2026, 11, 3, 23, 30, 0, 0, time.UTC)},
		bson.M{"_id": "a3", "run_id": "run-2", "topic_id": "topic-a", "source": "tiktok", "published_at": time.Date(2026, 11, 4, 2, 0, 0, 0, time.UTC)},
		bson.M{"_id": "a4", "run_id": "run-1", "topic_id": "topic-a", "source": "news", "published_at": time.Date(2026, 11, 4, 2, 0, 0, 0, time.UTC)})
	insert("topic_observations",
		bson.M{"_id": "to-1", "topic_id": "topic-a", "observed_at": t1, "status": "POTENTIAL_TOPIC", "conditions": bson.M{"enough_data": "TRUE"},
			"direction": "INCREASING", "items": int32(20), "channels": int32(10), "unknown_channel_items": int32(0), "platforms": int32(1),
			"outside_seed_ratio": 0.5, "reasons": bson.A{"SPREADING_OUTSIDE_SEED"}, "coverage_start": t1.Add(-240 * time.Hour)},
		bson.M{"_id": "to-2", "topic_id": "topic-a", "observed_at": t2, "status": "LOW_POTENTIAL", "conditions": bson.M{"enough_data": "TRUE"},
			"direction": "FALLING", "items": int32(2), "channels": int32(0), "unknown_channel_items": int32(2), "platforms": int32(1),
			"outside_seed_ratio": nil, "reasons": bson.A{}, "coverage_start": nil,
			"detection": bson.M{"decision": "TRUE", "z": 7.5, "items": int32(30), "expected": 4.0,
				"baseline_windows": bson.A{int32(3), nil, int32(5)}, "channels": int32(9), "spread": 0.8,
				"gates":   bson.M{"coverage": "TRUE", "volume": "TRUE", "channels": "TRUE", "coherent": "TRUE"},
				"reasons": bson.A{"ABOVE_THRESHOLD"}, "window_hours": int32(6)}})
	insert("trends", bson.M{"_id": "trend-a", "topic_id": "topic-a", "title": "vàng, giá", "status": "FALLING", "created_at": t1,
		"updated_at": t2, "evidence_document_ids": bson.A{"doc-1", "doc-2"}, "pre_trend_share": 0.01,
		"dynamics": bson.M{"posts": int32(26), "first_post_at": t1, "windows": bson.A{bson.M{"start": t1, "posts": int32(4)}}, "engagement_change": nil},
		"analysis": bson.M{"title": "Giá vàng biến động mạnh", "development": "SJC vượt mốc 90 triệu", "summary": "Tóm tắt biến động giá vàng.",
			"key_events": bson.A{"Giá vàng tăng đầu phiên."}, "entities": bson.A{"SJC"},
			"sentiment": bson.M{"positive": 0.2, "neutral": 0.5, "negative": 0.3}, "risk": "MEDIUM",
			"risk_probabilities":     bson.M{"LOW": 0.2, "MEDIUM": 0.65, "HIGH": 0.15},
			"on_story":               "DRIFTED",
			"on_story_probabilities": bson.M{"ON_STORY": 0.15, "DRIFTED": 0.7, "ABSORBED": 0.15},
			"recommendations":        bson.A{"Theo dõi diễn biến thị trường."}, "model": "gpt-6-luna", "generated_at": t2},
		"topic_at_open": bson.M{"name": "Giá vàng tăng", "summary": nil, "scope": "EVENT"},
		"story_events": bson.A{bson.M{"date": "2026-11-04", "text": "Giá SJC vượt 150 triệu.", "first_seen_run_id": "run-1", "first_seen_at": t1},
			bson.M{"date": nil, "text": "Ngân hàng tăng bán vàng.", "first_seen_run_id": "run-2", "first_seen_at": t2}}},
		// trend-b is a lifecycle v2 trend in its second wave; trend-a predates v2 and has no wave fields.
		bson.M{"_id": "trend-b", "topic_id": "topic-b", "title": "có, mình", "status": "RISING", "created_at": t1, "updated_at": t1,
			"evidence_document_ids": bson.A{}, "analysis": nil, "wave": int32(2), "share_24h": 0.031,
			"waves": bson.A{
				bson.M{"wave": int32(1), "started_at": t1.Add(-96 * time.Hour), "peak_at": t1.Add(-84 * time.Hour), "peak_share": 0.05},
				bson.M{"wave": int32(2), "started_at": t1.Add(-6 * time.Hour), "peak_at": nil, "peak_share": 0.031}}})
	insert("trend_observations",
		bson.M{"trend_id": "trend-a", "observed_at": t2, "status": "FALLING", "detection": nil, "items": int32(2), "sources": bson.M{"news": int32(2)}, "reasons": bson.A{"ACTIVITY_FALLING"}},
		bson.M{"trend_id": "trend-a", "observed_at": t1, "status": "RISING",
			"detection": bson.M{"decision": "TRUE", "z": 9.2, "items": int32(20), "expected": 2.0,
				"baseline_windows": bson.A{int32(2), int32(2), int32(3)}, "channels": int32(8), "spread": 0.82,
				"gates":   bson.M{"coverage": "TRUE", "volume": "TRUE", "channels": "TRUE", "coherent": "TRUE"},
				"reasons": bson.A{"ABOVE_THRESHOLD"}, "window_hours": int32(6)},
			"items": int32(20), "sources": bson.M{"news": int32(20)}, "reasons": bson.A{"TREND_DETECTED"}},
		bson.M{"trend_id": "trend-b", "observed_at": t1, "status": "RISING", "detection": nil, "items": int32(9),
			"sources": bson.M{"news": int32(9)}, "reasons": bson.A{}, "wave": int32(2), "share_24h": 0.031})
	insert("item_documents", bson.M{"_id": "doc-1", "content_item_id": "item-1"}, bson.M{"_id": "doc-2", "content_item_id": "item-1"})
	insert("content_items", bson.M{"_id": "item-1", "topic_membership": bson.M{"topic_id": "topic-a", "run_id": "r"}})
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
	if err != nil {
		t.Fatalf("snapshot: %v", err)
	}
	if topic := snapshot.Topics[0]; topic.LifecycleStatus == nil || *topic.LifecycleStatus != "ACTIVE" || topic.JoinedClusters != 1 || topic.LastSeenAt == "" {
		t.Fatalf("lifecycle = %v %d %q", topic.LifecycleStatus, topic.JoinedClusters, topic.LastSeenAt)
	}
	observations := snapshot.Topics[0].Observations
	if len(observations) != 2 || observations[0].Detection != nil {
		t.Fatalf("observations before v0.3 carry no detection: %+v", observations)
	}
	if detection := observations[1].Detection; detection == nil || detection.Decision != "TRUE" || *detection.Z != 7.5 ||
		detection.BaselineWindows[1] != nil || *detection.BaselineWindows[2] != 5 || detection.Gates["coherent"] != "TRUE" ||
		detection.WindowHours != 6 {
		t.Fatalf("detection = %+v", observations[1].Detection)
	}
	if analysis := snapshot.Topics[0].Analysis; analysis == nil || *analysis.Name != "Giá vàng tăng" || *analysis.Coherence != "MIXED" ||
		analysis.CoherenceProbabilities["MIXED"] != 0.6 || *analysis.Flagged || analysis.AnalyzedAt != "2026-11-04T18:00:00Z" ||
		!slices.Equal(analysis.KeyPoints, []string{"Giá SJC tăng mạnh."}) || *analysis.Domain != "ECONOMY" || analysis.DomainProbabilities["NEWS"] != 0.1 {
		t.Fatalf("analysis = %+v", snapshot.Topics[0].Analysis)
	}
	if len(snapshot.Topics) != 2 || snapshot.Topics[1].Analysis != nil {
		t.Fatalf("unanalyzed topic = %+v", snapshot.Topics)
	}
	series, err := repository.Snapshot(ctx, "series-a")
	if err != nil || len(series.Topics) != 1 || series.Topics[0].ID != "topic-series" || len(series.Trends) != 0 {
		t.Fatalf("series snapshot = %+v (%v)", series.Topics, err)
	}
	snapshot.Topics = snapshot.Topics[:1]
	if len(snapshot.Topics) != 1 || len(snapshot.Topics[0].Observations) != 2 || snapshot.Topics[0].Observations[0].Status != "POTENTIAL_TOPIC" {
		t.Fatalf("topics = %+v", snapshot.Topics)
	}
	if latest := snapshot.Topics[0].Observations[1]; latest.Authors != nil || latest.OutsideSeedRatio != nil {
		t.Fatalf("unknown authors must stay null: %+v", latest)
	}
	topic := snapshot.Topics[0]
	if topic.Sources["news"] != 20 || topic.Sources["tiktok"] != 6 {
		t.Fatalf("sources = %+v", topic.Sources)
	}
	if len(topic.Daily) != 2 || topic.Daily[0].Date != "2026-11-03" || topic.Daily[0].Counts["news"] != 1 ||
		topic.Daily[1].Date != "2026-11-04" || topic.Daily[1].Counts["news"] != 1 || topic.Daily[1].Counts["tiktok"] != 1 {
		t.Fatalf("daily = %+v", topic.Daily)
	}
	// doc-1 and doc-2 belong to the same item; the unknown sample document is skipped.
	if !slices.Equal(topic.RepresentativeIDs, []string{"item-1"}) || !slices.Equal(topic.SampleIDs, []string{"item-1"}) {
		t.Fatalf("representative = %v, sample = %v", topic.RepresentativeIDs, topic.SampleIDs)
	}
	trend := snapshot.Trends[0]
	if trend.PreTrendShare == nil || *trend.PreTrendShare != 0.01 || trend.Dynamics["posts"] != int32(26) || trend.Dynamics["first_post_at"] != format(t1) {
		t.Fatalf("dynamics not passed through: %+v %+v", trend.PreTrendShare, trend.Dynamics)
	}
	if window := trend.Dynamics["windows"].([]any)[0].(map[string]any); window["start"] != format(t1) {
		t.Fatalf("nested datetimes must be formatted: %+v", window)
	}
	if len(trend.Observations) != 2 || trend.Observations[0].Detection == nil || *trend.Observations[0].Detection.Z != 9.2 ||
		trend.Observations[1].Detection != nil || trend.EvidenceIDs[0] != "item-1" || len(trend.EvidenceIDs) != 1 {
		t.Fatalf("trend = %+v", trend)
	}
	if trend.ID != "trend-a" || trend.Wave != 1 || len(trend.Waves) != 0 || trend.Waves == nil || trend.Share24h != nil ||
		trend.Observations[0].Wave != 1 || trend.Observations[0].Share24h != nil {
		t.Fatalf("legacy trend must read as wave 1 without waves: %+v", trend)
	}
	if open := trend.TopicAtOpen; open == nil || *open.Name != "Giá vàng tăng" || open.Summary != nil || *open.Scope != "EVENT" {
		t.Fatalf("topic_at_open = %+v", trend.TopicAtOpen)
	}
	if events := trend.StoryEvents; len(events) != 2 || *events[0].Date != "2026-11-04" || events[0].FirstSeenRunID != "run-1" ||
		events[0].FirstSeenAt != "2026-11-04T12:00:00Z" || events[1].Date != nil || events[1].Text != "Ngân hàng tăng bán vàng." {
		t.Fatalf("story_events = %+v", trend.StoryEvents)
	}
	v2 := snapshot.Trends[1]
	if v2.TopicAtOpen != nil {
		t.Fatalf("a trend opened before v0.7 has no topic_at_open: %+v", v2.TopicAtOpen)
	}
	if v2.StoryEvents == nil || len(v2.StoryEvents) != 0 {
		t.Fatalf("a trend without story events reads as an empty list: %+v", v2.StoryEvents)
	}
	// The analysis history lists one topic's analyses oldest first, with the time formatted.
	insert("topic_analyses",
		bson.M{"_id": "topic-a:run-2", "topic_id": "topic-a", "run_id": "run-2", "evaluated_at": t2, "reason": "members changed",
			"member_count": int32(26), "name": "Tin vàng", "scope": "GENERAL", "coherence": "MIXED", "flagged": false, "model": "gpt-6-luna"},
		bson.M{"_id": "topic-a:run-1", "topic_id": "topic-a", "run_id": "run-1", "evaluated_at": t1, "reason": "new",
			"member_count": int32(20), "name": "Giá vàng tăng", "scope": "EVENT", "domain": "ECONOMY", "coherence": "COHERENT", "flagged": false, "model": "gpt-6-luna"},
		bson.M{"_id": "topic-b:run-2", "topic_id": "topic-b", "run_id": "run-2", "evaluated_at": t2, "reason": "new", "member_count": int32(5)})
	history, err := repository.ListTopicAnalyses(ctx, "topic-a")
	if err != nil {
		t.Fatalf("list topic analyses: %v", err)
	}
	if len(history) != 2 || history[0].RunID != "run-1" || *history[0].Scope != "EVENT" || history[0].EvaluatedAt != "2026-11-04T12:00:00Z" ||
		*history[0].Domain != "ECONOMY" || history[1].Domain != nil || history[1].Reason != "members changed" || *history[1].Scope != "GENERAL" || history[1].MemberCount != 26 {
		t.Fatalf("topic analyses = %+v", history)
	}
	if none, err := repository.ListTopicAnalyses(ctx, "missing"); err != nil || none == nil || len(none) != 0 {
		t.Fatalf("missing topic analyses = %v, %v", none, err)
	}
	insert("trend_analyses",
		bson.M{"_id": "trend-a:run-2", "trend_id": "trend-a", "topic_id": "topic-a", "run_id": "run-2", "evaluated_at": t2,
			"reason": "new or changed", "status": "PEAKED", "model_title": "Giá vàng lập đỉnh mới", "title": "Giá vàng tăng", "development": "SJC lập đỉnh",
			"summary": "SJC vượt mốc mới", "key_events": []string{"Vượt đỉnh"}, "sentiment_choice": "NEUTRAL", "risk": "MEDIUM",
			"on_story": "ON_STORY", "model": "gpt-6-luna"},
		bson.M{"_id": "trend-a:run-1", "trend_id": "trend-a", "topic_id": "topic-a", "run_id": "run-1", "evaluated_at": t1,
			"reason": "new or changed", "status": "RISING", "model_title": "Giá vàng tăng", "title": "Giá vàng tăng",
			"summary": "SJC tăng mạnh buổi sáng", "on_story": "ON_STORY", "model": "gpt-6-luna"},
		bson.M{"_id": "trend-b:run-2", "trend_id": "trend-b", "topic_id": "topic-b", "run_id": "run-2", "evaluated_at": t2, "reason": "new or changed", "status": "CANDIDATE"})
	trendHistory, err := repository.ListTrendAnalyses(ctx, "trend-a")
	if err != nil {
		t.Fatalf("list trend analyses: %v", err)
	}
	if len(trendHistory) != 2 || trendHistory[0].RunID != "run-1" || trendHistory[0].EvaluatedAt != "2026-11-04T12:00:00Z" ||
		trendHistory[0].ModelTitle == nil || *trendHistory[0].ModelTitle != "Giá vàng tăng" || trendHistory[0].KeyEvents == nil ||
		trendHistory[1].RunID != "run-2" || trendHistory[1].Status != "STABLE" || *trendHistory[1].ModelTitle != "Giá vàng lập đỉnh mới" ||
		trendHistory[0].Development != nil || trendHistory[1].Development == nil || *trendHistory[1].Development != "SJC lập đỉnh" ||
		!slices.Equal(trendHistory[1].KeyEvents, []string{"Vượt đỉnh"}) || *trendHistory[1].OnStory != "ON_STORY" {
		t.Fatalf("trend analyses = %+v", trendHistory)
	}
	if none, err := repository.ListTrendAnalyses(ctx, "missing"); err != nil || none == nil || len(none) != 0 {
		t.Fatalf("missing trend analyses = %v, %v", none, err)
	}
	if v2.ID != "trend-b" || v2.Wave != 2 || v2.Share24h == nil || *v2.Share24h != 0.031 || len(v2.Waves) != 2 ||
		v2.Waves[0].StartedAt != "2026-10-31T12:00:00Z" || v2.Waves[0].PeakAt == nil || *v2.Waves[0].PeakAt != "2026-11-01T00:00:00Z" ||
		v2.Waves[0].PeakShare != 0.05 || v2.Waves[1].Wave != 2 || v2.Waves[1].PeakAt != nil {
		t.Fatalf("v2 trend = %+v", v2)
	}
	if len(v2.Observations) != 1 || v2.Observations[0].Wave != 2 || v2.Observations[0].Share24h == nil || *v2.Observations[0].Share24h != 0.031 {
		t.Fatalf("v2 observations = %+v", v2.Observations)
	}
	if ta := trend.Analysis; ta == nil || *ta.Title != "Giá vàng biến động mạnh" || ta.Development == nil || *ta.Development != "SJC vượt mốc 90 triệu" || *ta.Risk != "MEDIUM" ||
		ta.Sentiment == nil || ta.Sentiment.Neutral != 0.5 || ta.RiskProbabilities["MEDIUM"] != 0.65 ||
		ta.OnStory == nil || *ta.OnStory != "DRIFTED" || ta.OnStoryProbabilities["DRIFTED"] != 0.7 ||
		!slices.Equal(ta.Entities, []string{"SJC"}) || ta.GeneratedAt != "2026-11-04T18:00:00Z" {
		t.Fatalf("trend analysis = %+v", trend.Analysis)
	}
	item := snapshot.Items[0]
	if *item.Title != "Giá vàng tăng" || item.Author != "Example" || len(item.Observations) != 1 || *item.TopicID != "topic-a" {
		t.Fatalf("item = %+v", item)
	}
	if snapshot.UpdatedAt == nil || *snapshot.UpdatedAt != "2026-11-04T18:00:00Z" {
		t.Fatalf("updated_at = %v", snapshot.UpdatedAt)
	}

	// Set, read back, reject invalid/missing, and clear human category override via HTTP handler.
	gin.SetMode(gin.TestMode)
	handler, err := NewHandler(repository, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatalf("handler: %v", err)
	}
	router := gin.New()
	if err := handler.RegisterRoutes(router.Group("/api/v1/admin/analytics")); err != nil {
		t.Fatalf("routes: %v", err)
	}
	req, _ := http.NewRequest(http.MethodPatch, "/api/v1/admin/analytics/topics/topic-a/category", strings.NewReader(`{"category":"GENERAL"}`))
	req.Header.Set("Content-Type", "application/json")
	rec := httptest.NewRecorder()
	router.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("patch category status = %d body = %s", rec.Code, rec.Body.String())
	}
	var patchBody struct {
		Data TopicCategoryUpdate `json:"data"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &patchBody); err != nil {
		t.Fatalf("decode patch response: %v", err)
	}
	if patchBody.Data.TopicID != "topic-a" || patchBody.Data.CategoryOverride == nil || patchBody.Data.CategoryOverride.Value != TopicCategoryGeneral {
		t.Fatalf("patch response = %+v", patchBody.Data)
	}
	var snapBody struct {
		Data Snapshot `json:"data"`
	}
	rec = httptest.NewRecorder()
	router.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/api/v1/admin/analytics/snapshot", nil))
	if err := json.Unmarshal(rec.Body.Bytes(), &snapBody); err != nil {
		t.Fatalf("decode refreshed snapshot: %v", err)
	}
	if snapBody.Data.Topics[0].CategoryOverride == nil || snapBody.Data.Topics[0].CategoryOverride.Value != TopicCategoryGeneral {
		t.Fatalf("snapshot category_override = %+v", snapBody.Data.Topics[0].CategoryOverride)
	}
	badReq, _ := http.NewRequest(http.MethodPatch, "/api/v1/admin/analytics/topics/topic-a/category", strings.NewReader(`{"category":"UNKNOWN"}`))
	rec = httptest.NewRecorder()
	router.ServeHTTP(rec, badReq)
	if rec.Code != http.StatusUnprocessableEntity {
		t.Fatalf("invalid category status = %d", rec.Code)
	}
	missingReq, _ := http.NewRequest(http.MethodPatch, "/api/v1/admin/analytics/topics/does-not-exist/category", strings.NewReader(`{"category":"NOISE"}`))
	rec = httptest.NewRecorder()
	router.ServeHTTP(rec, missingReq)
	if rec.Code != http.StatusNotFound {
		t.Fatalf("missing topic status = %d", rec.Code)
	}
	clearReq, _ := http.NewRequest(http.MethodPatch, "/api/v1/admin/analytics/topics/topic-a/category", strings.NewReader(`{"category":null}`))
	rec = httptest.NewRecorder()
	router.ServeHTTP(rec, clearReq)
	if rec.Code != http.StatusOK {
		t.Fatalf("clear category status = %d body = %s", rec.Code, rec.Body.String())
	}
	rec = httptest.NewRecorder()
	router.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/api/v1/admin/analytics/snapshot", nil))
	if err := json.Unmarshal(rec.Body.Bytes(), &snapBody); err != nil {
		t.Fatalf("decode cleared snapshot: %v", err)
	}
	if snapBody.Data.Topics[0].CategoryOverride != nil {
		t.Fatalf("cleared category_override = %+v", snapBody.Data.Topics[0].CategoryOverride)
	}
}

// TestTrendWaveMapping keeps v1 records readable: a missing or invalid wave reads as 1 and missing waves as an empty array.
func TestTrendWaveMapping(t *testing.T) {
	two, zero := int64(2), int64(0)
	if waveNumber(nil) != 1 || waveNumber(&zero) != 1 || waveNumber(&two) != 2 {
		t.Fatalf("waveNumber mapping is wrong")
	}
	if waves := trendWaves(nil); waves == nil || len(waves) != 0 {
		t.Fatalf("missing waves = %#v", waves)
	}
	started := time.Date(2026, 11, 20, 0, 0, 0, 0, time.FixedZone("ICT", 7*3600))
	peak := started.Add(12 * time.Hour)
	waves := trendWaves([]storedTrendWave{{Wave: 1, StartedAt: started, PeakAt: &peak, PeakShare: 0.04}, {Wave: 2, StartedAt: peak}})
	if len(waves) != 2 || waves[0].StartedAt != "2026-11-19T17:00:00Z" || waves[0].PeakAt == nil ||
		*waves[0].PeakAt != "2026-11-20T05:00:00Z" || waves[0].PeakShare != 0.04 || waves[1].PeakAt != nil {
		t.Fatalf("waves = %+v", waves)
	}
	encoded, err := json.Marshal(Trend{Wave: 1, Waves: []TrendWave{}})
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	if !strings.Contains(string(encoded), `"wave":1`) || !strings.Contains(string(encoded), `"waves":[]`) ||
		!strings.Contains(string(encoded), `"share_24h":null`) {
		t.Fatalf("trend json = %s", encoded)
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
		{"domain unknown field", fakeReader{}, http.MethodPatch, "/topics/t/domain", `{"category":"EVENT"}`, http.StatusBadRequest, "MALFORMED_REQUEST"},
		{"domain missing topic", fakeReader{err: ErrTopicNotFound}, http.MethodPatch, "/topics/t/domain", `{"domain":"NEWS"}`, http.StatusNotFound, "TOPIC_NOT_FOUND"},
		{"domain database down", fakeReader{err: fmt.Errorf("x: %w", ErrDatabaseUnavailable)}, http.MethodPatch, "/topics/t/domain", `{"domain":"NEWS"}`, http.StatusServiceUnavailable, "DATABASE_UNAVAILABLE"},
		{"actions", fakeReader{}, http.MethodGet, "/actions?subject_id=t", "", http.StatusOK, ""},
		{"actions database down", fakeReader{err: fmt.Errorf("x: %w", ErrDatabaseUnavailable)}, http.MethodGet, "/actions", "", http.StatusServiceUnavailable, "DATABASE_UNAVAILABLE"},
		{"topic analyses", fakeReader{}, http.MethodGet, "/topics/t/analyses", "", http.StatusOK, ""},
		{"topic analyses database down", fakeReader{err: fmt.Errorf("x: %w", ErrDatabaseUnavailable)}, http.MethodGet, "/topics/t/analyses", "", http.StatusServiceUnavailable, "DATABASE_UNAVAILABLE"},
		{"trend analyses", fakeReader{}, http.MethodGet, "/trends/r/analyses", "", http.StatusOK, ""},
		{"trend analyses database down", fakeReader{err: fmt.Errorf("x: %w", ErrDatabaseUnavailable)}, http.MethodGet, "/trends/r/analyses", "", http.StatusServiceUnavailable, "DATABASE_UNAVAILABLE"},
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
	insert("topics", bson.M{"_id": "topic-x", "name": "x", "created_at": base, "last_seen_at": base, "size": int32(3), "keywords": bson.A{}})
	insert("trends",
		bson.M{"_id": "trend-x", "topic_id": "topic-x", "title": "x", "status": "RISING", "created_at": base, "updated_at": base},
		bson.M{"_id": "trend-ended", "topic_id": "topic-x", "title": "old", "status": "ENDED", "created_at": base, "updated_at": base},
		bson.M{"_id": "trend-series", "topic_id": "topic-s", "title": "series", "status": "PEAKING", "created_at": base, "updated_at": base, "namespace": "series-a"})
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
	event := TopicCategoryEvent
	if _, err := repository.SetTopicCategory(ctx, "topic-x", &event); err != nil {
		t.Fatalf("set category: %v", err)
	}
	if _, err := repository.SetTopicCategory(ctx, "topic-x", nil); err != nil {
		t.Fatalf("clear category: %v", err)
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
	if err != nil || snapshot.Topics[0].DomainOverride == nil || snapshot.Topics[0].DomainOverride.Value != TopicDomainDrama ||
		snapshot.Topics[0].CategoryOverride != nil {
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
		dismissed.TrendBlockedUntil == nil || *dismissed.TrendBlockedUntil != "2026-11-30T08:10:00Z" || dismissed.TopicID != "topic-x" {
		t.Fatalf("dismiss = %+v (%v)", dismissed, err)
	}
	var storedTopicDoc bson.M
	if err := database.Collection("topics").FindOne(ctx, bson.M{"_id": "topic-x"}).Decode(&storedTopicDoc); err != nil {
		t.Fatalf("read topic: %v", err)
	}
	if blocked, ok := storedTopicDoc["trend_blocked_until"].(bson.DateTime); !ok || !blocked.Time().Equal(base.Add(10*time.Minute+TrendBlockDuration)) {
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
	if want := []ActionKind{ActionSetDomain, ActionSetDomain, ActionSetCategory, ActionSetCategory, ActionUnhide, ActionHide, ActionHide}; !slices.Equal(kinds(topicActions), want) {
		t.Fatalf("topic actions = %v", kinds(topicActions))
	}
	if cleared := topicActions[0]; cleared.Before["domain_override"] != "DRAMA" || cleared.After["domain_override"] != nil {
		t.Fatalf("clear domain action = %+v", cleared)
	}
	if set := topicActions[1]; set.Before["domain_override"] != nil || set.After["domain_override"] != "DRAMA" {
		t.Fatalf("set domain action = %+v", set)
	}
	topicActions = topicActions[2:]
	if first := topicActions[4]; first.Subject != ActionSubjectTopic || first.Reason == nil || *first.Reason != "SPAM" || first.Note != "ads" ||
		first.Before["hidden"] != nil || first.After["hidden"].(map[string]any)["reason"] != "SPAM" || len(first.ID) != 36 {
		t.Fatalf("first hide = %+v", first)
	}
	if second := topicActions[3]; second.Before["hidden"].(map[string]any)["reason"] != "SPAM" || second.Before["hidden"].(map[string]any)["at"] != "2026-11-23T08:02:00Z" {
		t.Fatalf("second hide before = %+v", second.Before)
	}
	if category := topicActions[1]; category.Before["category_override"] != nil || category.After["category_override"] != "EVENT" {
		t.Fatalf("set category = %+v", category)
	}
	if cleared := topicActions[0]; cleared.Before["category_override"] != "EVENT" || cleared.After["category_override"] != nil {
		t.Fatalf("clear category = %+v", cleared)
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
		dismiss.After["trend_blocked_until"] != "2026-11-30T08:10:00Z" || dismiss.Before["trend_blocked_until"] != nil ||
		dismiss.After["dismissal"].(map[string]any)["status_before"] != "RISING" {
		t.Fatalf("dismiss action = %+v", dismiss)
	}
	if restore := trendActions[2]; restore.After["status"] != "RISING" || restore.Before["trend_blocked_until"] != "2026-11-30T08:10:00Z" || restore.After["dismissal"] != nil {
		t.Fatalf("restore action = %+v", restore)
	}
	if latest := trendActions[0]; latest.Before["label"].(map[string]any)["value"] != "CONFIRMED" || latest.After["label"] != nil {
		t.Fatalf("clear label action = %+v", latest)
	}
	all, err := repository.ListActions(ctx, "")
	if err != nil || len(all) != 12 {
		t.Fatalf("all actions = %d (%v)", len(all), err)
	}

	// The HTTP layer over the real repository: CSV export and the history route.
	exported := request(t, repository, http.MethodGet, "/api/v1/admin/analytics/trend-labels.csv", "")
	if exported.Code != http.StatusOK || !strings.Contains(exported.Body.String(), "trend-series,topic-s,series,PEAKING,FALSE_ALARM,,") ||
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

// TestTrendAnalysisOnStoryMapping verifies on_story fields and empty-map defaults without MongoDB.
func TestTrendAnalysisOnStoryMapping(t *testing.T) {
	t.Parallel()
	ts := time.Date(2026, 12, 2, 10, 0, 0, 0, time.UTC)
	verdict := "ABSORBED"
	mapped := trendAnalysis(&storedTrendAnalysis{
		OnStory:              &verdict,
		OnStoryProbabilities: map[string]float64{"ON_STORY": 0.1, "DRIFTED": 0.2, "ABSORBED": 0.7},
		GeneratedAt:          ts,
	})
	if mapped.OnStory == nil || *mapped.OnStory != "ABSORBED" || mapped.OnStoryProbabilities["ABSORBED"] != 0.7 {
		t.Fatalf("mapped on_story = %+v", mapped)
	}
	unjudged := trendAnalysis(&storedTrendAnalysis{GeneratedAt: ts})
	if unjudged.OnStory != nil || unjudged.OnStoryProbabilities == nil || len(unjudged.OnStoryProbabilities) != 0 {
		t.Fatalf("unjudged on_story = %+v", unjudged)
	}
}
