// Package scraper defines scraper control models, services, and adapter contracts.
package scraper

import "time"

// Source identifies one supported scraper platform.
type Source string

const (
	// SourceThreads identifies the Threads scraper.
	SourceThreads Source = "threads"
	// SourceTikTok identifies the TikTok scraper.
	SourceTikTok Source = "tiktok"
	// SourceYouTube identifies the YouTube scraper.
	SourceYouTube Source = "youtube"
	// SourceNews identifies the News scraper.
	SourceNews Source = "news"
)

// IsValid reports whether the source is supported by the server.
func (s Source) IsValid() bool {
	switch s {
	case SourceThreads, SourceTikTok, SourceYouTube, SourceNews:
		return true
	default:
		return false
	}
}

// Schedule defines the local daily anchor and interval for automatic polling.
type Schedule struct {
	IsEnabled       bool   `bson:"is_enabled"`
	Timezone        string `bson:"timezone"`
	AnchorTime      string `bson:"anchor_time"`
	IntervalMinutes int    `bson:"interval_minutes"`
}

// RuntimeOverrides contains optional source-specific runtime settings.
// Nil fields use the scraper's environment defaults and are omitted from BSON.
type RuntimeOverrides struct {
	SeedItemLimit         *int     `bson:"seed_item_limit,omitempty"`
	KeywordItemLimit      *int     `bson:"keyword_item_limit,omitempty"`
	SeedTimeoutSeconds    *float64 `bson:"seed_timeout_seconds,omitempty"`
	KeywordTimeoutSeconds *float64 `bson:"keyword_timeout_seconds,omitempty"`
	PollTimeoutSeconds    *float64 `bson:"poll_timeout_seconds,omitempty"`
	RequestTimeoutSeconds *float64 `bson:"request_timeout_seconds,omitempty"`
	TargetDelaySeconds    *float64 `bson:"target_delay_seconds,omitempty"`
	TargetDelayMinSeconds *float64 `bson:"target_delay_min_seconds,omitempty"`
	TargetDelayMaxSeconds *float64 `bson:"target_delay_max_seconds,omitempty"`
	WorkerCount           *int     `bson:"worker_count,omitempty"`
	ItemLimitPerFeed      *int     `bson:"item_limit_per_feed,omitempty"`
}

// ScraperConfig contains the current control configuration for one scraper.
type ScraperConfig struct {
	Source           Source            `bson:"_id"`
	IsEnabled        bool              `bson:"is_enabled"`
	Schedule         Schedule          `bson:"schedule"`
	RuntimeOverrides *RuntimeOverrides `bson:"runtime_overrides"`
	Revision         int64             `bson:"revision"`
	CreatedAt        time.Time         `bson:"created_at"`
	UpdatedAt        time.Time         `bson:"updated_at"`
}

// ConfigReplacement contains only the mutable values of a scraper configuration.
type ConfigReplacement struct {
	IsEnabled        bool
	Schedule         Schedule
	RuntimeOverrides *RuntimeOverrides
}
