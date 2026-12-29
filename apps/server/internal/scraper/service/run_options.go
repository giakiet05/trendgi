package service

import (
	"context"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// RuntimeDefaultsReader reads a scraper's startup runtime defaults (GET /internal/runtime-config).
type RuntimeDefaultsReader interface {
	RuntimeDefaults(context.Context, model.Source) (map[string]any, error)
}

// effectiveOptions returns the configured overrides completed with the scraper's own defaults, so every
// run records the full settings it ran with. Overrides always win. When the defaults cannot be read
// (scraper unreachable, client without the endpoint) the overrides are returned unchanged and dispatch
// proceeds exactly as before.
//
// Parameters:
//   - ctx: request context bounding the defaults read.
//   - client: poll client; used only when it also implements RuntimeDefaultsReader.
//   - source: scraper whose defaults are read.
//   - overrides: configured runtime overrides, possibly nil.
//
// Returns the merged options, or nil when there are neither overrides nor defaults.
func effectiveOptions(ctx context.Context, client PollClient, source model.Source, overrides *model.RuntimeOverrides) *model.RuntimeOverrides {
	reader, ok := client.(RuntimeDefaultsReader)
	if !ok {
		return overrides
	}
	defaults, err := reader.RuntimeDefaults(ctx, source)
	if err != nil || len(defaults) == 0 {
		return overrides
	}
	merged := model.RuntimeOverrides{}
	if overrides != nil {
		merged = *overrides
	}
	integer := func(target **int, name string) {
		if value, ok := defaults[name].(float64); ok && *target == nil {
			number := int(value)
			*target = &number
		}
	}
	decimal := func(target **float64, name string) {
		if value, ok := defaults[name].(float64); ok && *target == nil {
			number := value
			*target = &number
		}
	}
	boolean := func(target **bool, name string) {
		if value, ok := defaults[name].(bool); ok && *target == nil {
			flag := value
			*target = &flag
		}
	}
	integer(&merged.SeedItemLimit, "seed_item_limit")
	integer(&merged.KeywordItemLimit, "keyword_item_limit")
	integer(&merged.CaptchaReloadRounds, "captcha_reload_rounds")
	integer(&merged.WorkerCount, "worker_count")
	integer(&merged.ItemLimitPerFeed, "item_limit_per_feed")
	decimal(&merged.SeedTimeoutSeconds, "seed_timeout_seconds")
	decimal(&merged.KeywordTimeoutSeconds, "keyword_timeout_seconds")
	decimal(&merged.PollTimeoutSeconds, "poll_timeout_seconds")
	decimal(&merged.RequestTimeoutSeconds, "request_timeout_seconds")
	decimal(&merged.TargetDelaySeconds, "target_delay_seconds")
	decimal(&merged.TargetDelayMinSeconds, "target_delay_min_seconds")
	decimal(&merged.TargetDelayMaxSeconds, "target_delay_max_seconds")
	boolean(&merged.DownloadImages, "download_images")
	boolean(&merged.FetchTranscript, "fetch_transcript")
	boolean(&merged.FetchComments, "fetch_comments")
	integer(&merged.CommentsPerTarget, "comments_per_target")
	integer(&merged.CommentsPerPost, "comments_per_post")
	return &merged
}
