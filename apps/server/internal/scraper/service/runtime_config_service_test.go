package service

import (
	"context"
	"errors"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"testing"
)

// runtimeClientFunc adapts a deterministic dependency for service tests.
type runtimeClientFunc func(context.Context, model.Source) (map[string]float64, error)

// RuntimeDefaults forwards the request to the supplied test function.
func (f runtimeClientFunc) RuntimeDefaults(ctx context.Context, source model.Source) (map[string]float64, error) {
	return f(ctx, source)
}

// TestRuntimeConfigService checks constructor, identity, timestamp, and errors.
func TestRuntimeConfigService(t *testing.T) {
	if _, err := NewRuntimeConfigService(nil); err == nil {
		t.Fatal("accepted nil client")
	}
	s, err := NewRuntimeConfigService(runtimeClientFunc(func(ctx context.Context, source model.Source) (map[string]float64, error) {
		return map[string]float64{"worker_count": 8}, nil
	}))
	if err != nil {
		t.Fatal(err)
	}
	got, err := s.GetRuntimeConfig(context.Background(), model.SourceNews)
	if err != nil || got.Source != model.SourceNews || got.Defaults["worker_count"] != 8 || got.ObservedAt.IsZero() {
		t.Fatalf("bad projection: %#v %v", got, err)
	}
	if _, err := s.GetRuntimeConfig(context.Background(), "invalid"); !errors.Is(err, model.ErrScraperNotFound) {
		t.Fatal("invalid source accepted")
	}
	for _, failure := range []error{model.ErrScraperUnavailable, context.Canceled} {
		s.client = runtimeClientFunc(func(context.Context, model.Source) (map[string]float64, error) { return nil, failure })
		if _, err := s.GetRuntimeConfig(context.Background(), model.SourceNews); !errors.Is(err, failure) {
			t.Fatalf("lost error: %v", err)
		}
	}
}
