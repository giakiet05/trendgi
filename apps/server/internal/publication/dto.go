package publication

// Public DTOs are the only shapes the public API returns. Every field here is on the ADR-0046 allowlist;
// adding a field means checking it against that list and the leak test in dto_test.go.

// PublicTrendBadge is the state of a topic's open trend.
type PublicTrendBadge struct {
	Status string `json:"status"`
	Wave   int64  `json:"wave"`
}

// PublicSourceEngagement aggregates observed engagement metrics for one platform on the public site (plan v0.9.8).
type PublicSourceEngagement struct {
	Posts            int64  `json:"posts" bson:"posts"`
	PostsWithMetrics int64  `json:"posts_with_metrics" bson:"posts_with_metrics"`
	Views            *int64 `json:"views" bson:"views"`
	Interactions     *int64 `json:"interactions" bson:"interactions"`
}

// PublicEngagement aggregates observed engagement totals and per-platform breakdown for a public topic.
type PublicEngagement struct {
	ViewsTotal        *int64                            `json:"views_total" bson:"views_total"`
	InteractionsTotal *int64                            `json:"interactions_total" bson:"interactions_total"`
	PostsTotal        int64                             `json:"posts_total" bson:"posts_total"`
	PostsWithMetrics  int64                             `json:"posts_with_metrics" bson:"posts_with_metrics"`
	BySource          map[string]PublicSourceEngagement `json:"by_source" bson:"by_source"`
}

// PublicScoreWeights records the TrendScore component weights used during evaluation.
type PublicScoreWeights struct {
	Burst      *float64 `json:"burst" bson:"burst"`
	Velocity   *float64 `json:"velocity" bson:"velocity"`
	Spread     *float64 `json:"spread" bson:"spread"`
	Coverage   *float64 `json:"coverage" bson:"coverage"`
	Engagement *float64 `json:"engagement" bson:"engagement"`
}

// PublicTrendScore is the 0-100 TrendScore and its five 0-1 components (B, V, S, C, E).
type PublicTrendScore struct {
	Score      *float64            `json:"score" bson:"score"`
	Burst      *float64            `json:"burst" bson:"burst"`
	Velocity   *float64            `json:"velocity" bson:"velocity"`
	Spread     *float64            `json:"spread" bson:"spread"`
	Coverage   *float64            `json:"coverage" bson:"coverage"`
	Engagement *float64            `json:"engagement" bson:"engagement"`
	Weights    *PublicScoreWeights `json:"weights,omitempty" bson:"weights"`
}

// PublicSentiment holds the sentiment probability distribution across positive, neutral and negative classes.
type PublicSentiment struct {
	Positive float64 `json:"positive" bson:"positive"`
	Neutral  float64 `json:"neutral" bson:"neutral"`
	Negative float64 `json:"negative" bson:"negative"`
}

// PublicAudienceGuidance holds one audience's stance, probabilities, rationale and concrete actions.
type PublicAudienceGuidance struct {
	Stance        *string            `json:"stance" bson:"stance"`
	Probabilities map[string]float64 `json:"probabilities" bson:"probabilities"`
	Rationale     *string            `json:"rationale" bson:"rationale"`
	Actions       []string           `json:"actions" bson:"actions"`
}

// PublicGuidance separates Marketing and Social Management actionable guidance.
type PublicGuidance struct {
	Marketing        *PublicAudienceGuidance `json:"marketing" bson:"marketing"`
	SocialManagement *PublicAudienceGuidance `json:"social_management" bson:"social_management"`
}

// PublicDynamicsWindow is one 6-hour activity window in a trend's spread timeline.
type PublicDynamicsWindow struct {
	Start       string `json:"start"`
	Posts       int64  `json:"posts"`
	Channels    int64  `json:"channels"`
	NewChannels int64  `json:"new_channels"`
}

// PublicDynamics summarizes aggregate spread metrics without exposing individual small-channel handles.
type PublicDynamics struct {
	EvaluatedAt      string                 `json:"evaluated_at"`
	WindowHours      int64                  `json:"window_hours"`
	FirstPostAt      string                 `json:"first_post_at"`
	FirstSource      string                 `json:"first_source"`
	Posts            int64                  `json:"posts"`
	Channels         int64                  `json:"channels"`
	OutsideSeedShare *float64               `json:"outside_seed_share"`
	TopChannelsShare *float64               `json:"top_channels_share"`
	SourceShares     map[string]float64     `json:"source_shares"`
	Windows          []PublicDynamicsWindow `json:"windows"`
}

// PublicDailyCount counts member posts on one local calendar day (YYYY-MM-DD, Asia/Ho_Chi_Minh) per source.
type PublicDailyCount struct {
	Date   string           `json:"date"`
	Counts map[string]int64 `json:"counts"`
}

// PublicZPoint records the Poisson z-score and lifecycle status at one trend evaluation.
type PublicZPoint struct {
	At     string   `json:"at"`
	Z      *float64 `json:"z"`
	Status string   `json:"status"`
}

// PublicLifecyclePoint is one chronological point on a trend's lifecycle curve, including pre-trend buildup.
type PublicLifecyclePoint struct {
	At               string   `json:"at"`
	Share24h         *float64 `json:"share_24h"`
	SmoothedShare24h *float64 `json:"smoothed_share_24h,omitempty"`
	Status           string   `json:"status"`
}

// PublicStoryEvent is one dated development of a trend's story, excluding internal run metadata.
type PublicStoryEvent struct {
	Date        *string `json:"date"`
	Text        string  `json:"text"`
	Major       bool    `json:"major"`
	FirstSeenAt string  `json:"first_seen_at"`
}

// PublicTimelineStep is one chronological development snapshot of a trend, excluding internal model metadata.
type PublicTimelineStep struct {
	At          string   `json:"at"`
	Status      string   `json:"status"`
	Development *string  `json:"development"`
	Summary     *string  `json:"summary"`
	KeyEvents   []string `json:"key_events"`
}

// PublicTopicCard is one topic in a ranking or list.
type PublicTopicCard struct {
	ShortID      string            `json:"short_id"`
	Slug         string            `json:"slug"`
	Name         string            `json:"name"`
	Domain       *string           `json:"domain"`
	Rank         *int              `json:"rank"`
	PreviousRank *int              `json:"previous_rank"`
	Pinned       bool              `json:"pinned"`
	Items        int64             `json:"items"`
	Items24h     *int64            `json:"items_24h"`
	Score        *float64          `json:"score"`
	Sentiment    *string           `json:"sentiment"`
	Risk         *string           `json:"risk"`
	Sources      map[string]int64  `json:"sources"`
	Engagement   *PublicEngagement `json:"engagement"`
	Trend        *PublicTrendBadge `json:"trend"`
	Development  *string           `json:"development"`
	Summary      *string           `json:"summary"`
	LastSeenAt   string            `json:"last_seen_at"`
}

// PublicRanking is the "Hot nhất" ranking.
type PublicRanking struct {
	Kind                string            `json:"kind"`
	EvaluatedAt         *string           `json:"evaluated_at"`
	PreviousEvaluatedAt *string           `json:"previous_evaluated_at"`
	Entries             []PublicTopicCard `json:"entries"`
}

// PublicWave is one heating-up episode shown on a topic page.
type PublicWave struct {
	Number    int64   `json:"number"`
	Status    string  `json:"status"`
	StartedAt string  `json:"started_at"`
	PeakAt    *string `json:"peak_at"`
	EndedAt   *string `json:"ended_at"`
}

// PublicPoint is the topic's item count at one evaluation.
type PublicPoint struct {
	At    string `json:"at"`
	Items int64  `json:"items"`
}

// PublicEvidence is one source post: title, outlet or channel, date, interactions and the original link.
type PublicEvidence struct {
	Title        *string `json:"title"`
	Source       string  `json:"source"`
	Channel      string  `json:"channel"`
	URL          string  `json:"url"`
	PublishedAt  *string `json:"published_at"`
	Interactions *int64  `json:"interactions"`
}

// PublicTopicLink points to another public topic.
type PublicTopicLink struct {
	ShortID string `json:"short_id"`
	Slug    string `json:"slug"`
	Name    string `json:"name"`
}

// PublicComment is one anonymized top comment shown on a public topic page (plan v0.9.8 3.9, Decision #4).
// Author identity is never exposed.
type PublicComment struct {
	Text        string  `json:"text"`
	Source      string  `json:"source"`
	Likes       *int64  `json:"likes"`
	PublishedAt *string `json:"published_at"`
	URL         string  `json:"url"`
}

// PublicTopic is the topic page.
type PublicTopic struct {
	PublicTopicCard
	CreatedAt          string             `json:"created_at"`
	Keywords           []string             `json:"keywords"`
	KeyEvents          []string             `json:"key_events"`
	Timeline           []PublicTimelineStep `json:"timeline"`
	StoryEvents        []PublicStoryEvent   `json:"story_events"`
	Entities           []string             `json:"entities"`
	SentimentBreakdown *PublicSentiment   `json:"sentiment_breakdown"`
	LatestScore        *PublicTrendScore  `json:"latest_score"`
	Guidance           *PublicGuidance    `json:"guidance"`
	Recommendations    []string           `json:"recommendations"`
	Dynamics           *PublicDynamics    `json:"dynamics"`
	Waves              []PublicWave       `json:"waves"`
	Volume             []PublicPoint      `json:"volume"`
	Daily              []PublicDailyCount     `json:"daily"`
	ZSeries            []PublicZPoint         `json:"z_series"`
	Lifecycle          []PublicLifecyclePoint `json:"lifecycle"`
	PreTrendShare      *float64               `json:"pre_trend_share,omitempty"`
	EndLevel           *float64               `json:"end_level,omitempty"`
	Evidence           []PublicEvidence       `json:"evidence"`
	Comments           []PublicComment    `json:"comments"`
	Related            []PublicTopicLink  `json:"related"`
	RedirectTo         *PublicTopicLink   `json:"redirect_to"`
}

// ArchiveFilter filters and sorts the public Explore / Archive listing.
type ArchiveFilter struct {
	Month     string
	Query     string
	Domain    string
	Status    string
	Sentiment string
	Risk      string
	Sort      string
}

// PublicSitemapEntry is one public topic URL.
type PublicSitemapEntry struct {
	ShortID   string `json:"short_id"`
	Slug      string `json:"slug"`
	UpdatedAt string `json:"updated_at"`
}

// PublicPage is a page of topic cards.
type PublicPage struct {
	Entries []PublicTopicCard `json:"entries"`
	Page    int               `json:"page"`
	Pages   int               `json:"pages"`
	Total   int               `json:"total"`
}

// PublicSourceStats counts collected posts per source in one day (Asia/Ho_Chi_Minh).
type PublicSourceStats struct {
	Date    string           `json:"date"`
	Sources map[string]int64 `json:"sources"`
}

// AdminTrendInfo describes a topic's open trend for admins, including its risk.
type AdminTrendInfo struct {
	ID     string  `json:"id"`
	Status string  `json:"status"`
	Risk   *string `json:"risk"`
}

// AdminTopicRow is one topic in the admin Public site tables.
type AdminTopicRow struct {
	ID           string            `json:"id"`
	ShortID      string            `json:"short_id"`
	Slug         string            `json:"slug"`
	Name         string            `json:"name"`
	Domain       *string           `json:"domain"`
	Category     string            `json:"category"`
	Decision     Decision          `json:"decision"`
	Publication  *Publication      `json:"publication"`
	Rank         *int              `json:"rank"`
	PreviousRank *int              `json:"previous_rank"`
	Items        int64             `json:"items"`
	Sources      map[string]int64  `json:"sources"`
	OpenTrend    *AdminTrendInfo   `json:"open_trend"`
	Development  *string           `json:"development"`
	Summary      *string           `json:"summary"`
	LastSeenAt   string            `json:"last_seen_at"`
	Trend        *PublicTrendBadge `json:"trend"`
}

// AdminSummary feeds the stat tiles and the sidebar badge.
type AdminSummary struct {
	Live          int     `json:"live"`
	Auto          int     `json:"auto"`
	Approved      int     `json:"approved"`
	Pinned        int     `json:"pinned"`
	Pending       int     `json:"pending"`
	OldestPending *string `json:"oldest_pending_since"`
	HiddenByAdmin int     `json:"hidden_by_admin"`
	Archive       int     `json:"archive"`
	EvaluatedAt   *string `json:"evaluated_at"`
}
