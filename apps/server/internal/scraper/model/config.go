package model

import "time"

// ScheduleMode selects what starts the automatic runs of a source.
type ScheduleMode string

const (
	// ScheduleModeQueue crawls every target on its own due time through the crawl queue.
	ScheduleModeQueue ScheduleMode = "QUEUE"
	// ScheduleModeSlots crawls all targets together at the schedule's daily slots.
	ScheduleModeSlots ScheduleMode = "SCHEDULE"
)

// Schedule defines the local daily anchor and interval for automatic polling.
type Schedule struct {
	IsEnabled       bool   `bson:"is_enabled"`
	Timezone        string `bson:"timezone"`
	AnchorTime      string `bson:"anchor_time"`
	IntervalMinutes int    `bson:"interval_minutes"`
	// TargetScope selects the target groups each scheduled run polls; empty (configs saved before
	// v0.8) means ALL.
	TargetScope RunTargetScope `bson:"target_scope,omitempty"`
	// Mode is empty until an admin chooses one; the server default (SCRAPER_QUEUE_SOURCES) then applies.
	Mode ScheduleMode `bson:"mode,omitempty"`
}

// UsesQueue reports whether the crawl queue owns the source, given the server default for it.
func (s Schedule) UsesQueue(byDefault bool) bool {
	if s.Mode == "" {
		return byDefault
	}
	return s.Mode == ScheduleModeQueue
}

// RuntimeOverrides contains optional source-specific runtime settings.
// Nil fields use the scraper's environment defaults and are omitted from BSON.
type RuntimeOverrides struct {
	SeedItemLimit         *int     `bson:"seed_item_limit,omitempty"`
	DownloadImages        *bool    `bson:"download_images,omitempty"`
	FetchTranscript       *bool    `bson:"fetch_transcript,omitempty"`
	FetchComments         *bool    `bson:"fetch_comments,omitempty"`
	CommentsPerTarget     *int     `bson:"comments_per_target,omitempty"`
	CommentsPerPost       *int     `bson:"comments_per_post,omitempty"`
	KeywordItemLimit      *int     `bson:"keyword_item_limit,omitempty"`
	SeedTimeoutSeconds    *float64 `bson:"seed_timeout_seconds,omitempty"`
	KeywordTimeoutSeconds *float64 `bson:"keyword_timeout_seconds,omitempty"`
	PollTimeoutSeconds    *float64 `bson:"poll_timeout_seconds,omitempty"`
	RequestTimeoutSeconds *float64 `bson:"request_timeout_seconds,omitempty"`
	TargetDelaySeconds    *float64 `bson:"target_delay_seconds,omitempty"`
	TargetDelayMinSeconds *float64 `bson:"target_delay_min_seconds,omitempty"`
	TargetDelayMaxSeconds *float64 `bson:"target_delay_max_seconds,omitempty"`
	CaptchaReloadRounds   *int     `bson:"captcha_reload_rounds,omitempty"`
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
