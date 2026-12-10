package analytics

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strconv"
	"sync"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/apicache"
	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/gin-gonic/gin"
)

type memoryCacheStore struct {
	mu   sync.Mutex
	gen  int
	data map[string][]byte
}

func newMemoryCacheStore() *memoryCacheStore {
	return &memoryCacheStore{gen: 1, data: map[string][]byte{}}
}

func (m *memoryCacheStore) Generation(context.Context) (string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return strconv.Itoa(m.gen), nil
}

func (m *memoryCacheStore) Get(_ context.Context, key string) ([]byte, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	val, ok := m.data[key]
	if !ok {
		return nil, errors.New("miss")
	}
	return append([]byte(nil), val...), nil
}

func (m *memoryCacheStore) Put(_ context.Context, key, gen string, value []byte, _ time.Duration) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if strconv.Itoa(m.gen) != gen {
		return nil
	}
	m.data[key] = append([]byte(nil), value...)
	return nil
}

func (m *memoryCacheStore) Invalidate(context.Context) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.gen++
	return nil
}

func (m *memoryCacheStore) Close() error { return nil }

type stubItemReader struct {
	Store
	listCalls   int
	detailCalls int
	listResult  ItemListResult
	detailRes   ItemDetailResult
	detailErr   error
}

func (s *stubItemReader) Insights(context.Context, string) (Insights, error) { return Insights{}, nil }
func (s *stubItemReader) List(context.Context, string, ListQuery) (ListResult, error) {
	return ListResult{}, nil
}
func (s *stubItemReader) Detail(context.Context, string, string, string) (Snapshot, error) {
	return Snapshot{}, nil
}
func (s *stubItemReader) ListItems(context.Context, ItemListQuery) (ItemListResult, error) {
	s.listCalls++
	return s.listResult, nil
}
func (s *stubItemReader) ItemDetail(context.Context, string, string) (ItemDetailResult, error) {
	s.detailCalls++
	if s.detailErr != nil {
		return ItemDetailResult{}, s.detailErr
	}
	return s.detailRes, nil
}

func TestParseItemListQuery(t *testing.T) {
	t.Run("defaults", func(t *testing.T) {
		q, err := ParseItemListQuery(url.Values{})
		if err != nil {
			t.Fatalf("unexpected error: %v", err)
		}
		if q.Number != 1 || q.Size != defaultItemPageSize {
			t.Fatalf("got page (%d, %d), want (1, %d)", q.Number, q.Size, defaultItemPageSize)
		}
	})

	t.Run("valid filters", func(t *testing.T) {
		values := url.Values{
			"q":            {"hello"},
			"source":       {"threads"},
			"topic":        {"unassigned"},
			"from":         {"2026-12-01"},
			"to":           {"2026-12-10"},
			"page[number]": {"2"},
			"page[size]":   {"50"},
		}
		q, err := ParseItemListQuery(values)
		if err != nil {
			t.Fatalf("unexpected error: %v", err)
		}
		if q.Source != "threads" || q.Topic != "unassigned" || q.Number != 2 || q.Size != 50 {
			t.Fatalf("unexpected query: %+v", q)
		}
	})

	invalidCases := []struct {
		name   string
		values url.Values
	}{
		{"unknown field", url.Values{"foo": {"bar"}}},
		{"bad size", url.Values{"page[size]": {"33"}}},
		{"bad source", url.Values{"source": {"instagram"}}},
		{"bad date", url.Values{"from": {"10-12-2026"}}},
		{"inverted dates", url.Values{"from": {"2026-12-10"}, "to": {"2026-12-01"}}},
		{"bad namespace", url.Values{"namespace": {"INVALID_NS"}}},
	}
	for _, tc := range invalidCases {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := ParseItemListQuery(tc.values); err == nil {
				t.Fatalf("expected validation error for %v", tc.values)
			}
		})
	}
}

func TestItemsServiceCacheAndHandler(t *testing.T) {
	gin.SetMode(gin.TestMode)
	logger := slog.New(slog.NewTextHandler(io.Discard, nil))
	cache := apicache.New(newMemoryCacheStore(), logger)
	defer func() { _ = cache.Close() }()

	title := "Post title"
	topicName := "Topic A"
	reader := &stubItemReader{
		listResult: ItemListResult{
			Items:  []ItemListRow{{ID: "item-1", Source: "threads", Title: &title, Author: "Alice"}},
			Page:   httpserver.PageMeta{Number: 1, Size: 20, TotalItems: 1, TotalPages: 1},
			Topics: []TopicOption{{ID: "topic-1", Name: topicName}},
		},
		detailRes: ItemDetailResult{
			Item:      Item{ID: "item-1", Source: "threads", Title: &title, Author: "Alice", Observations: []MetricPoint{}},
			TopicName: &topicName,
		},
	}

	handler, err := NewHandler(reader, logger)
	if err != nil {
		t.Fatal(err)
	}
	handler.ConfigureCache(cache, nil)
	router := gin.New()
	if err := handler.RegisterRoutes(router.Group("/analytics")); err != nil {
		t.Fatal(err)
	}

	call := func(path string) *httptest.ResponseRecorder {
		t.Helper()
		w := httptest.NewRecorder()
		router.ServeHTTP(w, httptest.NewRequest(http.MethodGet, path, nil))
		return w
	}

	// Twice on list: second request must hit Redis cache.
	for range 2 {
		w := call("/analytics/items?source=threads&page[size]=20")
		if w.Code != http.StatusOK {
			t.Fatalf("list status = %d, body = %s", w.Code, w.Body.String())
		}
		if got := w.Header().Get("Cache-Control"); got != "no-store" {
			t.Fatalf("Cache-Control = %q, want no-store", got)
		}
	}
	if reader.listCalls != 1 {
		t.Fatalf("listCalls = %d, want 1 (cached)", reader.listCalls)
	}

	// Twice on detail: second request must hit Redis cache.
	for range 2 {
		w := call("/analytics/items/item-1")
		if w.Code != http.StatusOK {
			t.Fatalf("detail status = %d, body = %s", w.Code, w.Body.String())
		}
		var payload struct {
			Data ItemDetailResult `json:"data"`
		}
		if err := json.Unmarshal(w.Body.Bytes(), &payload); err != nil {
			t.Fatal(err)
		}
		if payload.Data.Item.ID != "item-1" || payload.Data.TopicName == nil || *payload.Data.TopicName != topicName {
			t.Fatalf("unexpected detail payload: %+v", payload.Data)
		}
	}
	if reader.detailCalls != 1 {
		t.Fatalf("detailCalls = %d, want 1 (cached)", reader.detailCalls)
	}

	// Invalidation forces fresh DB reads.
	cache.Invalidate()
	if w := call("/analytics/items?source=threads&page[size]=20"); w.Code != http.StatusOK {
		t.Fatalf("post-invalidate list status = %d", w.Code)
	}
	if reader.listCalls != 2 {
		t.Fatalf("listCalls after invalidate = %d, want 2", reader.listCalls)
	}

	// Guard checks: namespace requires devMode, unknown params 400, missing item 404.
	if w := call("/analytics/items?namespace=series-1"); w.Code != http.StatusForbidden {
		t.Fatalf("namespace list status = %d, want 403", w.Code)
	}
	if w := call("/analytics/items/item-1?namespace=series-1"); w.Code != http.StatusForbidden {
		t.Fatalf("namespace detail status = %d, want 403", w.Code)
	}
	if w := call("/analytics/items?bad=1"); w.Code != http.StatusBadRequest {
		t.Fatalf("invalid query status = %d, want 400", w.Code)
	}
	reader.detailErr = ErrTopicNotFound
	if w := call("/analytics/items/missing-item"); w.Code != http.StatusNotFound {
		t.Fatalf("missing detail status = %d, want 404", w.Code)
	}
}
