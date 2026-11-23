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
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

type fakeReader struct {
	snapshot Snapshot
	err      error
}

func (f fakeReader) Snapshot(context.Context, string) (Snapshot, error) { return f.snapshot, f.err }

func (f fakeReader) SetTopicCategory(context.Context, string, *TopicCategory) (*TopicCategoryOverride, error) {
	return nil, f.err
}

func serve(t *testing.T, store Store) *httptest.ResponseRecorder {
	t.Helper()
	gin.SetMode(gin.TestMode)
	handler, err := NewHandler(store, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatalf("handler: %v", err)
	}
	router := gin.New()
	if err := handler.RegisterRoutes(router.Group("/api/v1/analytics")); err != nil {
		t.Fatalf("routes: %v", err)
	}
	recorder := httptest.NewRecorder()
	router.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, "/api/v1/analytics/snapshot", nil))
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
		devMode bool
		status  int
	}{{false, http.StatusForbidden}, {true, http.StatusOK}} {
		handler.devMode = tc.devMode
		router := gin.New()
		if err := handler.RegisterRoutes(router.Group("/api/v1/analytics")); err != nil {
			t.Fatalf("routes: %v", err)
		}
		recorder := httptest.NewRecorder()
		router.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, "/api/v1/analytics/snapshot?namespace=series-a", nil))
		if recorder.Code != tc.status {
			t.Fatalf("dev mode %v: expected %d, got %d", tc.devMode, tc.status, recorder.Code)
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
		"analysis": bson.M{"name": "Giá vàng tăng", "summary": "Bài viết về giá vàng.", "key_points": bson.A{"Giá SJC tăng mạnh."},
			"coherence": "MIXED", "coherence_probabilities": bson.M{"COHERENT": 0.3, "MIXED": 0.6, "INCOHERENT": 0.1}, "scope": "EVENT", "flagged": false,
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
		"updated_at": t2, "evidence_document_ids": bson.A{"doc-1", "doc-2"},
		"analysis": bson.M{"title": "Giá vàng biến động mạnh", "summary": "Tóm tắt biến động giá vàng.",
			"key_events": bson.A{"Giá vàng tăng đầu phiên."}, "entities": bson.A{"SJC"},
			"sentiment": bson.M{"positive": 0.2, "neutral": 0.5, "negative": 0.3}, "risk": "MEDIUM",
			"risk_probabilities": bson.M{"LOW": 0.2, "MEDIUM": 0.65, "HIGH": 0.15},
			"recommendations":    bson.A{"Theo dõi diễn biến thị trường."}, "model": "gpt-6-luna", "generated_at": t2}},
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
		!slices.Equal(analysis.KeyPoints, []string{"Giá SJC tăng mạnh."}) {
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
	if len(trend.Observations) != 2 || trend.Observations[0].Detection == nil || *trend.Observations[0].Detection.Z != 9.2 ||
		trend.Observations[1].Detection != nil || trend.EvidenceIDs[0] != "item-1" || len(trend.EvidenceIDs) != 1 {
		t.Fatalf("trend = %+v", trend)
	}
	if trend.ID != "trend-a" || trend.Wave != 1 || len(trend.Waves) != 0 || trend.Waves == nil || trend.Share24h != nil ||
		trend.Observations[0].Wave != 1 || trend.Observations[0].Share24h != nil {
		t.Fatalf("legacy trend must read as wave 1 without waves: %+v", trend)
	}
	v2 := snapshot.Trends[1]
	if v2.ID != "trend-b" || v2.Wave != 2 || v2.Share24h == nil || *v2.Share24h != 0.031 || len(v2.Waves) != 2 ||
		v2.Waves[0].StartedAt != "2026-10-31T12:00:00Z" || v2.Waves[0].PeakAt == nil || *v2.Waves[0].PeakAt != "2026-11-01T00:00:00Z" ||
		v2.Waves[0].PeakShare != 0.05 || v2.Waves[1].Wave != 2 || v2.Waves[1].PeakAt != nil {
		t.Fatalf("v2 trend = %+v", v2)
	}
	if len(v2.Observations) != 1 || v2.Observations[0].Wave != 2 || v2.Observations[0].Share24h == nil || *v2.Observations[0].Share24h != 0.031 {
		t.Fatalf("v2 observations = %+v", v2.Observations)
	}
	if ta := trend.Analysis; ta == nil || *ta.Title != "Giá vàng biến động mạnh" || *ta.Risk != "MEDIUM" ||
		ta.Sentiment == nil || ta.Sentiment.Neutral != 0.5 || ta.RiskProbabilities["MEDIUM"] != 0.65 ||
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
	if err := handler.RegisterRoutes(router.Group("/api/v1/analytics")); err != nil {
		t.Fatalf("routes: %v", err)
	}
	req, _ := http.NewRequest(http.MethodPatch, "/api/v1/analytics/topics/topic-a/category", strings.NewReader(`{"category":"GENERAL"}`))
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
	router.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/api/v1/analytics/snapshot", nil))
	if err := json.Unmarshal(rec.Body.Bytes(), &snapBody); err != nil {
		t.Fatalf("decode refreshed snapshot: %v", err)
	}
	if snapBody.Data.Topics[0].CategoryOverride == nil || snapBody.Data.Topics[0].CategoryOverride.Value != TopicCategoryGeneral {
		t.Fatalf("snapshot category_override = %+v", snapBody.Data.Topics[0].CategoryOverride)
	}
	badReq, _ := http.NewRequest(http.MethodPatch, "/api/v1/analytics/topics/topic-a/category", strings.NewReader(`{"category":"UNKNOWN"}`))
	rec = httptest.NewRecorder()
	router.ServeHTTP(rec, badReq)
	if rec.Code != http.StatusUnprocessableEntity {
		t.Fatalf("invalid category status = %d", rec.Code)
	}
	missingReq, _ := http.NewRequest(http.MethodPatch, "/api/v1/analytics/topics/does-not-exist/category", strings.NewReader(`{"category":"NOISE"}`))
	rec = httptest.NewRecorder()
	router.ServeHTTP(rec, missingReq)
	if rec.Code != http.StatusNotFound {
		t.Fatalf("missing topic status = %d", rec.Code)
	}
	clearReq, _ := http.NewRequest(http.MethodPatch, "/api/v1/analytics/topics/topic-a/category", strings.NewReader(`{"category":null}`))
	rec = httptest.NewRecorder()
	router.ServeHTTP(rec, clearReq)
	if rec.Code != http.StatusOK {
		t.Fatalf("clear category status = %d body = %s", rec.Code, rec.Body.String())
	}
	rec = httptest.NewRecorder()
	router.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/api/v1/analytics/snapshot", nil))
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
