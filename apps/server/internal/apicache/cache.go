// Package apicache implements bounded cache-aside reads without caching HTTP envelopes or authorization.
package apicache

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"log/slog"
	"strconv"
	"sync/atomic"
	"time"

	"golang.org/x/sync/singleflight"
)

// Store isolates Redis operations, including atomic generation-checked writes.
type Store interface {
	Generation(context.Context) (string, error)
	Get(context.Context, string) ([]byte, error)
	Put(context.Context, string, string, []byte, time.Duration) error
	Invalidate(context.Context) error
	Close() error
}

const warnThrottleWindow = 60 * time.Second

// Manager owns shared loaders, their lifetime, concurrency and local outage bypass.
type Manager struct {
	store           Store
	logger          *slog.Logger
	root            context.Context
	cancel          context.CancelFunc
	flights         singleflight.Group
	slots           chan struct{}
	bypass          atomic.Int64
	lastWarn        atomic.Int64
	localGeneration atomic.Uint64
}

// warnThrottled emits a cache warning with the underlying error at most once per warnThrottleWindow.
func (m *Manager) warnThrottled(msg, operation string, err error) {
	now := time.Now().UnixNano()
	prev := m.lastWarn.Load()
	if prev > 0 && now-prev < warnThrottleWindow.Nanoseconds() {
		return
	}
	if !m.lastWarn.CompareAndSwap(prev, now) {
		return
	}
	m.logger.Warn(msg, "operation", operation, "error", err)
}

// New creates a cache manager; nil store retains bounded loading with cache disabled.
func New(store Store, logger *slog.Logger) *Manager {
	ctx, cancel := context.WithCancel(context.Background())
	return &Manager{store: store, logger: logger, root: ctx, cancel: cancel, slots: make(chan struct{}, 8)}
}

// Close cancels shared loaders and releases the optional Redis connection pool.
func (m *Manager) Close() error {
	m.cancel()
	if m.store != nil {
		return m.store.Close()
	}
	return nil
}

// Invalidate fences old loaders after a committed write; failures bypass Redis locally for the longest TTL.
func (m *Manager) Invalidate() {
	m.localGeneration.Add(1)
	if m.store == nil {
		return
	}
	ctx, cancel := context.WithTimeout(m.root, 300*time.Millisecond)
	defer cancel()
	if err := m.store.Invalidate(ctx); err != nil {
		m.bypass.Store(time.Now().Add(60 * time.Second).UnixNano())
		m.warnThrottled("API cache invalidation failed; bypassing cache", "invalidate", err)
	}
}

// Load returns JSON data from Redis or a coalesced, time-bounded loader; errors are never cached.
// The caller can cancel waiting without cancelling work shared with other callers.
func (m *Manager) Load(ctx context.Context, key string, ttl time.Duration, loader func(context.Context) (any, error)) ([]byte, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if ttl <= 0 || ttl > 60*time.Second {
		return nil, errors.New("API cache TTL must be within 60 seconds")
	}
	localGeneration := m.localGeneration.Load()
	generation := ""
	if m.store != nil && time.Now().UnixNano() > m.bypass.Load() {
		op, cancel := context.WithTimeout(ctx, 100*time.Millisecond)
		var err error
		generation, err = m.store.Generation(op)
		cancel()
		if err != nil {
			m.warnThrottled("API cache unavailable", "generation", err)
		}
	}
	sum := sha256.Sum256([]byte(key))
	cacheKey := "thesis:api:v1:" + generation + ":" + hex.EncodeToString(sum[:])
	if generation != "" {
		op, cancel := context.WithTimeout(ctx, 100*time.Millisecond)
		data, err := m.store.Get(op, cacheKey)
		cancel()
		if err == nil && json.Valid(data) {
			m.logger.Debug("API cache hit", "key_hash", hex.EncodeToString(sum[:8]))
			return data, nil
		}
	}
	result := m.flights.DoChan(cacheKey+":"+strconv.FormatUint(localGeneration, 10), func() (any, error) {
		work, cancel := context.WithTimeout(m.root, 8*time.Second)
		defer cancel()
		select {
		case m.slots <- struct{}{}:
			defer func() { <-m.slots }()
		case <-work.Done():
			return nil, work.Err()
		}
		started := time.Now()
		value, err := loader(work)
		if err != nil {
			return nil, err
		}
		data, err := json.Marshal(value)
		if err != nil {
			return nil, err
		}
		if generation != "" && len(data) <= 2<<20 && time.Now().UnixNano() > m.bypass.Load() {
			op, stop := context.WithTimeout(work, 100*time.Millisecond)
			// Deterministic jitter spreads expiry across keys without exceeding the policy TTL.
			expiry := ttl - time.Duration(sum[0]%10)*ttl/100
			err = m.store.Put(op, cacheKey, generation, data, expiry)
			stop()
			if err != nil {
				m.warnThrottled("API cache fill failed", "fill", err)
			}
		}
		m.logger.Debug("API cache loaded", "key_hash", hex.EncodeToString(sum[:8]), "bytes", len(data), "duration_ms", time.Since(started).Milliseconds())
		return data, nil
	})
	select {
	case <-ctx.Done():
		return nil, ctx.Err()
	case r := <-result:
		if r.Err != nil {
			return nil, r.Err
		}
		return r.Val.([]byte), nil
	}
}

// Read decodes cached JSON into a fresh value, preventing callers from mutating shared cache objects.
func Read[T any](ctx context.Context, m *Manager, key string, ttl time.Duration, loader func(context.Context) (T, error)) (T, error) {
	var value T
	if m == nil {
		return loader(ctx)
	}
	data, err := m.Load(ctx, key, ttl, func(c context.Context) (any, error) { return loader(c) })
	if err != nil {
		return value, err
	}
	err = json.Unmarshal(data, &value)
	return value, err
}
