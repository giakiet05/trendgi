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
	"strings"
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
	quality := "COHERENT"
	onStory := "ON_STORY"
	score := 78.4
	size1, size2, items24h := int64(120), int64(45), int64(38)
	views, inter := int64(50000), int64(1200)
	updated := time.Date(2026, 12, 15, 5, 0, 0, 0, time.UTC)

	store := &fakeExportStore{
		pagesByCollection: map[string][][]ListItem{
			"trends": {
				{{
					ID: "tr-1", TopicID: "tp-1", Name: "Hội nghị G20 2026", Domain: &domain,
					Status: "RISING", Wave: 2, OnStory: &onStory, Score: &score,
					Label: &ListLabel{Value: "CONFIRMED", Note: "Verified"},
					Items24h: &items24h, Size: &size1,
					Engagement: &ListEngagement{Interactions: &inter, Views: &views},
					Sources:    map[string]int64{"news": 40, "facebook": 80},
					Updated:    updated,
				}},
				{{
					ID: "tr-2", TopicID: "tp-2", Name: "Phở Thìn", Domain: &domain,
					Status: "STABLE", Wave: 1, Size: &size2,
					Sources: map[string]int64{"tiktok": 45},
					Updated: updated,
				}},
			},
			"topics": {
				{{
					ID: "tp-1", Name: "Hội nghị G20 2026", Category: "EVENT", Domain: &domain,
					Quality: &quality, Reviewed: true, OpenTrendID: "tr-1", Status: "RISING",
					Size: &size1, Sources: map[string]int64{"news": 40, "youtube": 10},
					Keywords: []Keyword{{Term: "G20", Weight: 0.9}, {Term: "Miami", Weight: 0.7}},
					Updated:  updated,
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
	if store.lastQuery.Domain != "NEWS" || store.lastQuery.Namespace != "bt-v0918" || !store.lastQuery.NoSparkline {
		t.Fatalf("query filters not forwarded: %+v", store.lastQuery)
	}

	// Topics CSV includes keywords and quality.
	wt := doReq("/api/v1/admin/analytics/topics/export?tab=EVENT&format=csv")
	if wt.Code != http.StatusOK {
		t.Fatalf("topics csv status = %d body = %s", wt.Code, wt.Body.String())
	}
	tRows, err := csv.NewReader(bytes.NewReader(bytes.TrimPrefix(wt.Body.Bytes(), utf8BOM))).ReadAll()
	if err != nil || len(tRows) != 2 {
		t.Fatalf("expected header + 1 topic row, got err=%v rows=%d", err, len(tRows))
	}
	if !strings.Contains(strings.Join(tRows[1], ","), "G20; Miami") {
		t.Fatalf("keywords missing in topics csv: %+v", tRows[1])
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
