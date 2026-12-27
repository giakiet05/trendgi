package analytics

import (
	"bytes"
	"context"
	"encoding/csv"
	"encoding/json"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"slices"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/gin-gonic/gin"
)

type fakeExportStore struct {
	fakeReader
	pagesByCollection map[string][][]ListItem
	lastQuery         ListQuery
}

func (f *fakeExportStore) Insights(context.Context, string) (Insights, error) {
	return Insights{}, nil
}

func (f *fakeExportStore) Detail(context.Context, string, string, string) (Snapshot, error) {
	return Snapshot{}, nil
}

func (f *fakeExportStore) ListItems(context.Context, ItemListQuery) (ItemListResult, error) {
	return ItemListResult{}, nil
}

func (f *fakeExportStore) ItemDetail(context.Context, string, string) (ItemDetailResult, error) {
	return ItemDetailResult{}, nil
}

func (f *fakeExportStore) List(_ context.Context, collection string, q ListQuery) (ListResult, error) {
	f.lastQuery = q
	pages := f.pagesByCollection[collection]
	var total int64
	for _, p := range pages {
		total += int64(len(p))
	}
	idx := int(q.Number) - 1
	var items []ListItem
	if idx >= 0 && idx < len(pages) {
		items = pages[idx]
	}
	return ListResult{
		Items: items,
		Page: httpserver.PageMeta{
			Number:     q.Number,
			Size:       q.Size,
			TotalItems: total,
			TotalPages: int64(len(pages)),
		},
	}, nil
}

// TestExportListStreamsFilteredTrendsAndTopics verifies CSV/JSON export, multi-page aggregation, and guards.
func TestExportListStreamsFilteredTrendsAndTopics(t *testing.T) {
	gin.SetMode(gin.TestMode)
	domain := "NEWS"
	neutral, confirmed, reason := "NEUTRAL", true, "COOLED_DOWN"
	size, posts, peak := int64(120), int64(38), int64(61)
	views, inter := int64(50000), int64(1200)
	updated := time.Date(2026, 12, 15, 5, 0, 0, 0, time.UTC)

	store := &fakeExportStore{
		pagesByCollection: map[string][][]ListItem{
			"trends": {
				{{
					ID: "tr-1", TopicID: "tp-1", Name: "Hội nghị G20 2026", Domain: &domain,
					Status: "RISING", Sentiment: &neutral, StartedAt: &updated,
					Label:    &ListLabel{Value: "CONFIRMED", Note: "Verified"},
					Posts24h: &posts, PeakPosts: &peak, Size: &size,
					Engagement: &ListEngagement{Interactions: &inter, Views: &views},
					Sources:    map[string]int64{"news": 40, "facebook": 80},
					Updated:    updated,
				}},
				{{
					ID: "tr-2", TopicID: "tp-2", Name: "Phở Thìn", Domain: &domain,
					Status: "ENDED", EndReason: &reason, EndedAt: &updated,
					Sources: map[string]int64{"tiktok": 45},
					Updated: updated,
				}},
			},
			"topics": {
				{{
					ID: "tp-1", Name: "Hội nghị G20 2026", Domain: &domain,
					Confirmed: &confirmed, OpenTrendID: "tr-1", Status: "RISING", Sentiment: &neutral,
					Size: &size, Sources: map[string]int64{"news": 40, "youtube": 10},
					Updated: updated,
				}},
			},
		},
	}

	logger := slog.New(slog.NewTextHandler(io.Discard, nil))
	handler, err := NewHandler(store, logger)
	if err != nil {
		t.Fatal(err)
	}
	handler.devMode = true
	handler.ConfigureCache(nil, nil)
	router := gin.New()
	if err := handler.RegisterRoutes(router.Group("/api/v1/admin/analytics")); err != nil {
		t.Fatal(err)
	}

	doReq := func(path string) *httptest.ResponseRecorder {
		w := httptest.NewRecorder()
		router.ServeHTTP(w, httptest.NewRequest(http.MethodGet, path, nil))
		return w
	}

	// Trends CSV aggregates both pages and respects filter params.
	w := doReq("/api/v1/admin/analytics/trends/export?status=ALL&domain=NEWS&format=csv&namespace=bt-v0918")
	if w.Code != http.StatusOK {
		t.Fatalf("trends csv status = %d body = %s", w.Code, w.Body.String())
	}
	if !bytes.HasPrefix(w.Body.Bytes(), utf8BOM) {
		t.Fatal("trends csv missing UTF-8 BOM")
	}
	rows, err := csv.NewReader(bytes.NewReader(bytes.TrimPrefix(w.Body.Bytes(), utf8BOM))).ReadAll()
	if err != nil || len(rows) != 3 {
		t.Fatalf("expected header + 2 rows, got err=%v rows=%d", err, len(rows))
	}
	if rows[1][0] != "tr-1" || rows[2][0] != "tr-2" {
		t.Fatalf("unexpected trend rows: %+v", rows)
	}
	column := func(rows [][]string, row int, name string) string { return rows[row][slices.Index(rows[0], name)] }
	for name, want := range map[string]string{"posts_24h": "38", "peak_posts": "61", "sentiment": "NEUTRAL", "label": "CONFIRMED", "facebook": "80", "news": "40",
		"interactions": "1200", "started_at": formatExportTime(updated), "ended_at": "", "updated_at": formatExportTime(updated)} {
		if got := column(rows, 1, name); got != want {
			t.Fatalf("trend %s = %q, want %q", name, got, want)
		}
	}
	if column(rows, 2, "end_reason") != "COOLED_DOWN" || column(rows, 2, "posts_24h") != "" {
		t.Fatalf("ended trend row = %+v", rows[2])
	}
	if store.lastQuery.Domain != "NEWS" || store.lastQuery.Namespace != "bt-v0918" || !store.lastQuery.NoSparkline {
		t.Fatalf("query filters not forwarded: %+v", store.lastQuery)
	}

	// Topics CSV carries the confirmed state and the labels.
	wt := doReq("/api/v1/admin/analytics/topics/export?tab=CONFIRMED&format=csv")
	if wt.Code != http.StatusOK {
		t.Fatalf("topics csv status = %d body = %s", wt.Code, wt.Body.String())
	}
	tRows, err := csv.NewReader(bytes.NewReader(bytes.TrimPrefix(wt.Body.Bytes(), utf8BOM))).ReadAll()
	if err != nil || len(tRows) != 2 {
		t.Fatalf("expected header + 1 topic row, got err=%v rows=%d", err, len(tRows))
	}
	if column(tRows, 1, "confirmed") != "true" || column(tRows, 1, "youtube") != "10" || column(tRows, 1, "open_trend_id") != "tr-1" {
		t.Fatalf("topic row = %+v", tRows[1])
	}

	// Trends JSON export.
	wj := doReq("/api/v1/admin/analytics/trends/export?format=json")
	if wj.Code != http.StatusOK {
		t.Fatalf("trends json status = %d", wj.Code)
	}
	var payload map[string]any
	if err := json.Unmarshal(wj.Body.Bytes(), &payload); err != nil {
		t.Fatalf("invalid json: %v", err)
	}
	if int(payload["count"].(float64)) != 2 {
		t.Fatalf("expected count=2, got %+v", payload)
	}

	// Invalid format returns 400.
	bad := doReq("/api/v1/admin/analytics/trends/export?format=xlsx")
	if bad.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 on invalid format, got %d", bad.Code)
	}

	// Non-dev handler blocks namespace query with 403.
	prodHandler, err := NewHandler(store, logger)
	if err != nil {
		t.Fatal(err)
	}
	prodHandler.ConfigureCache(nil, nil)
	prodRouter := gin.New()
	if err := prodHandler.RegisterRoutes(prodRouter.Group("/api/v1/admin/analytics")); err != nil {
		t.Fatal(err)
	}
	wf := httptest.NewRecorder()
	prodRouter.ServeHTTP(wf, httptest.NewRequest(http.MethodGet, "/api/v1/admin/analytics/trends/export?namespace=bt-v0918&format=csv", nil))
	if wf.Code != http.StatusForbidden {
		t.Fatalf("expected 403 for namespace in non-dev mode, got %d", wf.Code)
	}
}
