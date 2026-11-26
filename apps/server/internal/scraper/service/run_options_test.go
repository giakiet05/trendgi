package service

import (
	"context"
	"errors"
	"testing"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// defaultsClient is a poll client that also serves runtime defaults.
type defaultsClient struct {
	PollClient
	defaults map[string]any
	err      error
}

// RuntimeDefaults returns the configured defaults or error.
func (c defaultsClient) RuntimeDefaults(context.Context, model.Source) (map[string]any, error) {
	return c.defaults, c.err
}

// TestEffectiveOptionsFillsDefaultsAndKeepsOverrides covers merge precedence and fallbacks.
func TestEffectiveOptionsFillsDefaultsAndKeepsOverrides(t *testing.T) {
	limit := 7
	overrides := &model.RuntimeOverrides{SeedItemLimit: &limit}
	client := defaultsClient{defaults: map[string]any{"seed_item_limit": float64(30), "keyword_item_limit": float64(20),
		"poll_timeout_seconds": float64(3600), "target_delay_min_seconds": float64(10), "download_images": true}}
	got := effectiveOptions(context.Background(), client, model.SourceFacebook, overrides)
	if *got.SeedItemLimit != 7 || *got.KeywordItemLimit != 20 || *got.PollTimeoutSeconds != 3600 || *got.TargetDelayMinSeconds != 10 || !*got.DownloadImages {
		t.Fatalf("unexpected merge: %+v", got)
	}
	if got.FetchTranscript != nil || got.WorkerCount != nil {
		t.Fatalf("fields absent from defaults must stay unset: %+v", got)
	}
	if *overrides.SeedItemLimit != 7 || overrides.KeywordItemLimit != nil {
		t.Fatal("configured overrides were mutated")
	}
	empty := effectiveOptions(context.Background(), client, model.SourceFacebook, nil)
	if empty == nil || *empty.SeedItemLimit != 30 {
		t.Fatalf("defaults must apply without overrides: %+v", empty)
	}
	failing := defaultsClient{err: errors.New("unreachable")}
	if got := effectiveOptions(context.Background(), failing, model.SourceFacebook, overrides); got != overrides {
		t.Fatal("an unreadable default must keep the overrides unchanged")
	}
	var plain PollClient
	if got := effectiveOptions(context.Background(), plain, model.SourceFacebook, nil); got != nil {
		t.Fatal("a client without defaults must keep nil options")
	}
}
