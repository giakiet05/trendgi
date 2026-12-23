package publication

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
)

type pubMemCache struct {
	mu   sync.Mutex
	gen  int
	data map[string][]byte
}

func (m *pubMemCache) Generation(context.Context) (string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return strconv.Itoa(m.gen), nil
}

func (m *pubMemCache) Get(_ context.Context, key string) ([]byte, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	val, ok := m.data[key]
	if !ok {
		return nil, errors.New("miss")
	}
	return append([]byte(nil), val...), nil
}

func (m *pubMemCache) Put(_ context.Context, key, gen string, value []byte, _ time.Duration) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if strconv.Itoa(m.gen) != gen {
		return nil
	}
	m.data[key] = append([]byte(nil), value...)
	return nil
}

func (m *pubMemCache) Invalidate(context.Context) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.gen++
	return nil
}

func (m *pubMemCache) Close() error { return nil }

type countingPubStore struct {
	*fakeStore
	topicReads int
}

func (s *countingPubStore) Topics(ctx context.Context) ([]TopicRecord, error) {
	s.topicReads++
	return s.fakeStore.Topics(ctx)
}

func TestAdminReadsUseAPICache(t *testing.T) {
	now := time.Date(2026, 12, 10, 12, 0, 0, 0, time.UTC)
	base := &fakeStore{
		rules: DefaultRules(),
		topics: []TopicRecord{
			{
				ID:         "topic-1",
				Name:       "Topic One",
				Summary:    ptr("Summary"),
				Risk:       ptr("LOW"),
				Domain:     ptr("NEWS"),
				LastSeenAt: now,
				Sources:    map[string]int64{"threads": 10},
			},
		},
		trends: []TrendRecord{
			{
				ID:        "trend-1",
				TopicID:   "topic-1",
				Status:    "RISING",
				StartedAt: now,
				UpdatedAt: now,
			},
		},
	}
	store := &countingPubStore{fakeStore: base}
	logger := slog.New(slog.NewTextHandler(io.Discard, nil))
	svc, err := NewService(store, logger)
	if err != nil {
		t.Fatal(err)
	}
	svc.now = func() time.Time { return now }

	cache := apicache.New(&pubMemCache{gen: 1, data: map[string][]byte{}}, logger)
	defer func() { _ = cache.Close() }()
	svc.SetAPICache(cache)

	// AdminTopics: second call hits cache.
	for range 2 {
		if _, err := svc.AdminTopics(context.Background(), ViewLive); err != nil {
			t.Fatalf("AdminTopics failed: %v", err)
		}
	}
	if store.topicReads != 1 {
		t.Fatalf("topicReads after 2 AdminTopics = %d, want 1", store.topicReads)
	}

	// AdminTopic: second call hits cache.
	for range 2 {
		if _, err := svc.AdminTopic(context.Background(), "topic-1"); err != nil {
			t.Fatalf("AdminTopic failed: %v", err)
		}
	}
	if store.topicReads != 2 {
		t.Fatalf("topicReads after 2 AdminTopic = %d, want 2", store.topicReads)
	}

	// Summary: second call hits cache.
	for range 2 {
		if _, err := svc.Summary(context.Background()); err != nil {
			t.Fatalf("Summary failed: %v", err)
		}
	}
	if store.topicReads != 3 {
		t.Fatalf("topicReads after 2 Summary = %d, want 3", store.topicReads)
	}

	// Invalidation forces fresh read.
	cache.Invalidate()
	if _, err := svc.Summary(context.Background()); err != nil {
		t.Fatalf("Summary after invalidate failed: %v", err)
	}
	if store.topicReads != 4 {
		t.Fatalf("topicReads after invalidate = %d, want 4", store.topicReads)
	}
}

// namespacePubStore records the backtest namespace every snapshot read was asked for.
type namespacePubStore struct {
	*fakeStore
	scopes []any
}

// Topics records the namespace of ctx and returns the fake topics.
func (s *namespacePubStore) Topics(ctx context.Context) ([]TopicRecord, error) {
	s.scopes = append(s.scopes, namespaceScope(ctx))
	return s.fakeStore.Topics(ctx)
}

// TestAdminReadsKeepTheBacktestNamespaceThroughTheCache guards against the detached loader context reading live data.
func TestAdminReadsKeepTheBacktestNamespaceThroughTheCache(t *testing.T) {
	store := &namespacePubStore{fakeStore: &fakeStore{rules: DefaultRules()}}
	logger := slog.New(slog.NewTextHandler(io.Discard, nil))
	svc, err := NewService(store, logger)
	if err != nil {
		t.Fatal(err)
	}
	cache := apicache.New(&pubMemCache{gen: 1, data: map[string][]byte{}}, logger)
	defer func() { _ = cache.Close() }()
	svc.SetAPICache(cache)

	ctx := WithNamespace(context.Background(), "series-1")
	if _, err := svc.AdminTopics(ctx, ViewLive); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.AdminTopic(ctx, "missing"); !errors.Is(err, ErrTopicNotFound) {
		t.Fatalf("AdminTopic error = %v, want ErrTopicNotFound", err)
	}
	if _, err := svc.Summary(ctx); err != nil {
		t.Fatal(err)
	}
	if len(store.scopes) != 3 {
		t.Fatalf("snapshot reads = %d, want 3", len(store.scopes))
	}
	for i, scope := range store.scopes {
		if scope != "series-1" {
			t.Fatalf("read %d used namespace %v, want series-1", i, scope)
		}
	}
}
