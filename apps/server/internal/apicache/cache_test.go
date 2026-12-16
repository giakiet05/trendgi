package apicache

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"os"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// testManager binds cache tests to a real Redis instance when supplied by the disposable test stack.
func testManager(t *testing.T) *Manager {
	t.Helper()
	url := os.Getenv("REDIS_TEST_URL")
	if url == "" {
		t.Skip("REDIS_TEST_URL is required")
	}
	store, err := Open(url)
	if err != nil {
		t.Fatal(err)
	}
	m := New(store, slog.New(slog.NewTextHandler(io.Discard, nil)))
	m.Invalidate()
	t.Cleanup(func() {
		if err := m.Close(); err != nil {
			t.Error(err)
		}
	})
	return m
}

// TestRedisReadLifecycle verifies lazy fill, hits, invalidation, key isolation and finite expiry.
func TestRedisReadLifecycle(t *testing.T) {
	m := testManager(t)
	ctx := context.Background()
	var calls atomic.Int64
	load := func(context.Context) (int64, error) { return calls.Add(1), nil }
	for range 2 {
		v, err := Read(ctx, m, "lifecycle", 50*time.Millisecond, load)
		if err != nil || v != 1 {
			t.Fatalf("hit: %d %v", v, err)
		}
	}
	if v, err := Read(ctx, m, "other", time.Second, load); err != nil || v != 2 {
		t.Fatalf("key isolation: %d %v", v, err)
	}
	m.Invalidate()
	if v, err := Read(ctx, m, "lifecycle", 50*time.Millisecond, load); err != nil || v != 3 {
		t.Fatalf("invalidate: %d %v", v, err)
	}
	time.Sleep(75 * time.Millisecond)
	if v, err := Read(ctx, m, "lifecycle", time.Second, load); err != nil || v != 4 {
		t.Fatalf("expiry: %d %v", v, err)
	}
}

// TestStampedeAndCallerCancellation proves one loader serves simultaneous callers even when its first waiter cancels.
func TestStampedeAndCallerCancellation(t *testing.T) {
	m := testManager(t)
	started := make(chan struct{})
	release := make(chan struct{})
	var calls atomic.Int64
	loader := func(context.Context) (string, error) {
		if calls.Add(1) == 1 {
			close(started)
		}
		<-release
		return "value", nil
	}
	ctx, cancel := context.WithCancel(context.Background())
	first := make(chan error, 1)
	go func() { _, err := Read(ctx, m, "stampede", time.Second, loader); first <- err }()
	<-started
	var wg sync.WaitGroup
	for range 30 {
		wg.Go(func() {
			value, err := Read(context.Background(), m, "stampede", time.Second, loader)
			if err != nil || value != "value" {
				t.Errorf("shared read: %q %v", value, err)
			}
		})
	}
	cancel()
	if err := <-first; !errors.Is(err, context.Canceled) {
		t.Fatalf("cancel: %v", err)
	}
	// Waiters arrive while the original loader is still running.
	time.Sleep(25 * time.Millisecond)
	close(release)
	wg.Wait()
	if calls.Load() != 1 {
		t.Fatalf("stampede made %d DB calls", calls.Load())
	}
}

// TestInvalidationFencesOldLoader verifies an old read cannot repopulate the current generation.
func TestInvalidationFencesOldLoader(t *testing.T) {
	m := testManager(t)
	started := make(chan struct{})
	release := make(chan struct{})
	done := make(chan error, 1)
	go func() {
		_, err := Read(context.Background(), m, "race", time.Second, func(context.Context) (string, error) { close(started); <-release; return "old", nil })
		done <- err
	}()
	<-started
	m.Invalidate()
	fresh := func(context.Context) (string, error) { return "new", nil }
	if v, err := Read(context.Background(), m, "race", time.Second, fresh); err != nil || v != "new" {
		t.Fatalf("new read: %s %v", v, err)
	}
	close(release)
	if err := <-done; err != nil {
		t.Fatal(err)
	}
	if v, err := Read(context.Background(), m, "race", time.Second, fresh); err != nil || v != "new" {
		t.Fatalf("old loader resurrected data: %s %v", v, err)
	}
}

// TestLoaderErrorsAreNotCached verifies a failed DB read can recover on the next request.
func TestLoaderErrorsAreNotCached(t *testing.T) {
	m := New(nil, slog.New(slog.NewTextHandler(io.Discard, nil)))
	defer func() {
		if err := m.Close(); err != nil {
			t.Error(err)
		}
	}()
	_, err := Read(context.Background(), m, "error", time.Second, func(context.Context) (int, error) { return 0, errors.New("database offline") })
	if err == nil {
		t.Fatal("loader error was swallowed")
	}
	if v, err := Read(context.Background(), m, "error", time.Second, func(context.Context) (int, error) { return 7, nil }); err != nil || v != 7 {
		t.Fatalf("recovery: %d %v", v, err)
	}
}

// TestRedisOutageAndBoundedFallback verifies cache failures do not amplify distinct-key loader concurrency.
func TestRedisOutageAndBoundedFallback(t *testing.T) {
	store, err := Open("redis://127.0.0.1:1/0")
	if err != nil {
		t.Fatal(err)
	}
	m := New(store, slog.New(slog.NewTextHandler(io.Discard, nil)))
	t.Cleanup(func() {
		if err := m.Close(); err != nil {
			t.Error(err)
		}
	})
	var active, peak atomic.Int64
	var wg sync.WaitGroup
	for i := range 24 {
		wg.Go(func() {
			value, err := Read(context.Background(), m, fmt.Sprintf("outage-%d", i), time.Second, func(context.Context) (int, error) {
				n := active.Add(1)
				for old := peak.Load(); n > old; old = peak.Load() {
					if peak.CompareAndSwap(old, n) {
						break
					}
				}
				defer active.Add(-1)
				time.Sleep(10 * time.Millisecond)
				return i, nil
			})
			if err != nil || value != i {
				t.Errorf("fallback: %d %v", value, err)
			}
		})
	}
	wg.Wait()
	if peak.Load() > 8 {
		t.Fatalf("unbounded DB fallback: %d", peak.Load())
	}
	m.Invalidate()
	if m.bypass.Load() <= time.Now().UnixNano() {
		t.Fatal("invalidation outage did not bypass stale cache")
	}
}

// TestOutageInvalidationSeparatesOldFlight preserves read-after-write even while Redis is unavailable.
func TestOutageInvalidationSeparatesOldFlight(t *testing.T) {
	store, err := Open("redis://127.0.0.1:1/0")
	if err != nil {
		t.Fatal(err)
	}
	m := New(store, slog.New(slog.NewTextHandler(io.Discard, nil)))
	t.Cleanup(func() {
		if err := m.Close(); err != nil {
			t.Error(err)
		}
	})
	started := make(chan struct{})
	release := make(chan struct{})
	defer close(release)
	go func() {
		if _, err := Read(context.Background(), m, "outage-mutation", time.Second, func(context.Context) (string, error) { close(started); <-release; return "old", nil }); err != nil && !errors.Is(err, context.Canceled) {
			t.Error(err)
		}
	}()
	<-started
	m.Invalidate()
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	value, err := Read(ctx, m, "outage-mutation", time.Second, func(context.Context) (string, error) { return "new", nil })
	if err != nil || value != "new" {
		t.Fatalf("post-commit read joined an obsolete flight during outage: %q %v", value, err)
	}
}

// TestWarnThrottledIncludesError verifies outage warnings include the underlying error and are rate-limited.
func TestWarnThrottledIncludesError(t *testing.T) {
	store, err := Open("redis://127.0.0.1:1/0")
	if err != nil {
		t.Fatal(err)
	}
	var buf bytes.Buffer
	m := New(store, slog.New(slog.NewTextHandler(&buf, nil)))
	t.Cleanup(func() {
		if err := m.Close(); err != nil {
			t.Error(err)
		}
	})
	for range 3 {
		m.Invalidate()
	}
	lines := strings.Split(strings.TrimSpace(buf.String()), "\n")
	if len(lines) != 1 {
		t.Fatalf("expected 1 throttled warning line, got %d: %s", len(lines), buf.String())
	}
	if !strings.Contains(lines[0], "error=") {
		t.Fatalf("warning line missing error attribute: %s", lines[0])
	}
}
