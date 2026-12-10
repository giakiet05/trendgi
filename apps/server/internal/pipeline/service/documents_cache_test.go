package service

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"strconv"
	"sync"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/apicache"
	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

type docMemStore struct {
	mu   sync.Mutex
	gen  int
	data map[string][]byte
}

func (m *docMemStore) Generation(context.Context) (string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return strconv.Itoa(m.gen), nil
}

func (m *docMemStore) Get(_ context.Context, key string) ([]byte, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	val, ok := m.data[key]
	if !ok {
		return nil, errors.New("miss")
	}
	return append([]byte(nil), val...), nil
}

func (m *docMemStore) Put(_ context.Context, key, gen string, value []byte, _ time.Duration) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if strconv.Itoa(m.gen) != gen {
		return nil
	}
	m.data[key] = append([]byte(nil), value...)
	return nil
}

func (m *docMemStore) Invalidate(context.Context) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.gen++
	return nil
}

func (m *docMemStore) Close() error { return nil }

type countingDocReader struct {
	listCalls   int
	detailCalls int
}

func (r *countingDocReader) Summary(context.Context) (model.Summary, error) {
	return model.Summary{}, nil
}

func (r *countingDocReader) ListDocuments(context.Context, model.DocumentListOptions) (model.Page[model.ItemDocument], error) {
	r.listCalls++
	return model.Page[model.ItemDocument]{
		Items:      []model.ItemDocument{{ID: "01950000-0000-7000-8000-000000000001"}},
		TotalItems: 1,
	}, nil
}

func (r *countingDocReader) GetDocument(_ context.Context, id string) (model.DocumentDetail, error) {
	r.detailCalls++
	return model.DocumentDetail{Document: model.ItemDocument{ID: id}}, nil
}

func (r *countingDocReader) GetClusterMap(context.Context, string) (model.ClusterMap, error) {
	return model.ClusterMap{}, nil
}

func TestDocumentReadsUseAPICache(t *testing.T) {
	logger := slog.New(slog.NewTextHandler(io.Discard, nil))
	cache := apicache.New(&docMemStore{gen: 1, data: map[string][]byte{}}, logger)
	defer func() { _ = cache.Close() }()

	docs := &countingDocReader{}
	svc := &Service{docs: docs}
	svc.SetAPICache(cache)

	opts := model.DocumentListOptions{PageNumber: 1, PageSize: 20, Source: "threads"}
	for range 2 {
		page, err := svc.ListDocuments(context.Background(), opts)
		if err != nil {
			t.Fatalf("ListDocuments failed: %v", err)
		}
		if page.TotalItems != 1 || len(page.Items) != 1 {
			t.Fatalf("unexpected page: %+v", page)
		}
	}
	if docs.listCalls != 1 {
		t.Fatalf("listCalls = %d, want 1 (cached)", docs.listCalls)
	}

	docID := "01950000-0000-7000-8000-000000000001"
	for range 2 {
		detail, err := svc.GetDocument(context.Background(), docID)
		if err != nil {
			t.Fatalf("GetDocument failed: %v", err)
		}
		if detail.Document.ID != docID {
			t.Fatalf("unexpected detail: %+v", detail)
		}
	}
	if docs.detailCalls != 1 {
		t.Fatalf("detailCalls = %d, want 1 (cached)", docs.detailCalls)
	}

	cache.Invalidate()
	if _, err := svc.ListDocuments(context.Background(), opts); err != nil {
		t.Fatalf("post-invalidate ListDocuments failed: %v", err)
	}
	if docs.listCalls != 2 {
		t.Fatalf("listCalls after invalidate = %d, want 2", docs.listCalls)
	}
}
