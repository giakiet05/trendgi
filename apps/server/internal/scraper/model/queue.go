package model

import "time"

const (
	// TargetKindSeed and TargetKindKeyword name the two target kinds of the private poll contract.
	TargetKindSeed    = "SEED"
	TargetKindKeyword = "KEYWORD"
	// TargetCompleted, TargetFailed and TargetNotAttempted are the per-target outcomes of a poll.
	TargetCompleted    = "COMPLETED"
	TargetFailed       = "FAILED"
	TargetNotAttempted = "NOT_ATTEMPTED"
)

// TargetResult is what a scraper reports about one target of a finished poll.
type TargetResult struct {
	Kind      string `bson:"kind" json:"kind"`
	Key       string `bson:"key" json:"key"`
	State     string `bson:"state" json:"state"`
	ItemCount int64  `bson:"item_count" json:"item_count"`
	// PostsPerDay is estimated from the publication times this crawl saw.
	PostsPerDay       float64    `bson:"posts_per_day" json:"posts_per_day"`
	LatestPublishedAt *time.Time `bson:"latest_published_at,omitempty" json:"latest_published_at"`
	ErrorCode         *string    `bson:"error_code,omitempty" json:"error_code"`
}

// CrawlState is the crawl queue's memory of one target: when it is due and how often it posts.
type CrawlState struct {
	ID        string    `bson:"_id"`
	Source    Source    `bson:"source"`
	Kind      string    `bson:"kind"`
	Key       string    `bson:"key"`
	NextDueAt time.Time `bson:"next_due_at"`
	// IntervalHours is the interval chosen after the last successful crawl, kept for inspection.
	IntervalHours int `bson:"interval_hours"`
	// PostsPerDay is how often the target posts, nil until the first success: a moving average for seeds,
	// the latest search for keywords.
	PostsPerDay *float64 `bson:"posts_per_day,omitempty"`
	// VisiblePosts is how many posts the latest successful crawl saw.
	VisiblePosts        int64      `bson:"visible_posts,omitempty"`
	LatestPublishedAt   *time.Time `bson:"latest_published_at,omitempty"`
	LastAttemptAt       *time.Time `bson:"last_attempt_at,omitempty"`
	LastSuccessAt       *time.Time `bson:"last_success_at,omitempty"`
	ConsecutiveFailures int        `bson:"consecutive_failures"`
	LastError           string     `bson:"last_error,omitempty"`
	// Dormant marks a seed with no post for two weeks, a candidate for an admin to turn off.
	Dormant bool `bson:"dormant"`
	// LastRunID is the last run applied to this state, so a repeated settlement changes nothing.
	LastRunID string    `bson:"last_run_id,omitempty"`
	CreatedAt time.Time `bson:"created_at"`
	UpdatedAt time.Time `bson:"updated_at"`
}

// SourceQueueState is the crawl queue's memory of one source.
type SourceQueueState struct {
	Source Source `bson:"_id"`
	// PausedUntil keeps the source idle after failed runs; nil means it may run.
	PausedUntil *time.Time `bson:"paused_until,omitempty"`
	FailedRuns  int        `bson:"failed_runs"`
	// BlockedRuns counts failed runs in a row that the platform blocked.
	BlockedRuns int `bson:"blocked_runs"`
	// KeywordsPausedUntil rests only the keywords after the platform blocked a search; seeds go on.
	KeywordsPausedUntil *time.Time `bson:"keywords_paused_until,omitempty"`
	// BlockedSearchRuns counts runs in a row whose searches were blocked.
	BlockedSearchRuns int `bson:"blocked_search_runs,omitempty"`
	// StoppedAt keeps the source off until an admin saves its configuration or schedule after this time.
	StoppedAt *time.Time `bson:"stopped_at,omitempty"`
	// StopReason is the error code that stopped the source.
	StopReason string     `bson:"stop_reason,omitempty"`
	LastRunAt  *time.Time `bson:"last_run_at,omitempty"`
	// NextBatchAt keeps a source with a daily target cap idle until its latest batch is paid for.
	NextBatchAt *time.Time `bson:"next_batch_at,omitempty"`
	// PaceFactor stretches the gap between batches of a source with a daily target cap after a block; zero
	// means the normal gap.
	PaceFactor float64 `bson:"pace_factor,omitempty"`
	// TargetDelaySeconds is the adaptive delay between targets; zero means not adapted yet.
	TargetDelaySeconds float64 `bson:"target_delay_seconds"`
	LastRunID          string  `bson:"last_run_id,omitempty"`
}

// CrawlStateID returns the stable identity of one target's crawl state.
func CrawlStateID(source Source, kind, key string) string {
	return string(source) + ":" + kind + ":" + key
}

// Key returns the target's identity inside its source: the seed key or the search query.
func (t PollTarget) Key() string {
	if t.Kind == TargetKindKeyword {
		return t.Query
	}
	return t.TargetKey
}
