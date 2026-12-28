package publication

// Public DTOs are the only shapes the public API returns. Every field here is on the ADR-0046 allowlist;
// adding a field means checking it against that list and the leak test in dto_test.go.

// PublicTrendBadge is the state of a topic's open trend.
type PublicTrendBadge struct {
	Status string `json:"status"`
	// Number says how many times the topic has been hot, this time included.
	Number    int    `json:"number"`
	StartedAt string `json:"started_at"`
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

// PublicAudienceGuidance holds one audience's stance, rationale and concrete actions.
type PublicAudienceGuidance struct {
	Stance    *string  `json:"stance" bson:"stance"`
	Rationale *string  `json:"rationale" bson:"rationale"`
	Actions   []string `json:"actions" bson:"actions"`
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

// PublicLifecyclePoint is one run on the topic's activity curve.
type PublicLifecyclePoint struct {
	At string `json:"at"`
	// Posts counts the posts of the 24 hours before At.
	Posts int64 `json:"posts"`
	// Status is EMERGING, RISING or FALLING while a trend was open, ENDED in the run that closed it, NONE otherwise.
	Status string `json:"status"`
}

// PublicStoryEvent is one dated development of a topic's story, excluding internal run metadata.
type PublicStoryEvent struct {
	Date        *string `json:"date"`
	Text        string  `json:"text"`
	Major       bool    `json:"major"`
	FirstSeenAt string  `json:"first_seen_at"`
}

// PublicTimelineStep is one chronological content update of a topic, excluding internal model metadata.
type PublicTimelineStep struct {
	At          string  `json:"at"`
	Development *string `json:"development"`
	Summary     *string `json:"summary"`
}

// PublicTopicCard is one topic in a ranking or list.
type PublicTopicCard struct {
	ShortID      string  `json:"short_id"`
	Slug         string  `json:"slug"`
	Name         string  `json:"name"`
	Domain       *string `json:"domain"`
	Rank         *int    `json:"rank"`
	PreviousRank *int    `json:"previous_rank"`
	// Score orders the ranking, 0 to 100; null when the topic is not ranked.
	Score  *float64 `json:"score"`
	Pinned bool     `json:"pinned"`
	// Items counts every post of the topic, Items24h those of the 24 hours before the latest evaluation.
	Items      int64             `json:"items"`
	Items24h   *int64            `json:"items_24h"`
	Sentiment  *string           `json:"sentiment"`
	Risk       *string           `json:"risk"`
	Sources    map[string]int64  `json:"sources"`
	Engagement *PublicEngagement `json:"engagement"`
	Trend      *PublicTrendBadge `json:"trend"`
	// EndedAt is when the last trend ended; null while one is open.
	EndedAt     *string `json:"ended_at"`
	Development *string `json:"development"`
	Summary     *string `json:"summary"`
	LastSeenAt  string  `json:"last_seen_at"`
}

// PublicRanking is the "Hot nhất" ranking.
type PublicRanking struct {
	Kind                string            `json:"kind"`
	EvaluatedAt         *string           `json:"evaluated_at"`
	PreviousEvaluatedAt *string           `json:"previous_evaluated_at"`
	Entries             []PublicTopicCard `json:"entries"`
}

// PublicTrendPeriod is one period in which the topic was hot.
type PublicTrendPeriod struct {
	Number    int     `json:"number"`
	Status    string  `json:"status"`
	StartedAt string  `json:"started_at"`
	PeakPosts int64   `json:"peak_posts"`
	PeakAt    *string `json:"peak_at"`
	EndedAt   *string `json:"ended_at"`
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

// PublicFacet is one part of a large topic, such as a team in a football season.
type PublicFacet struct {
	Name    string `json:"name"`
	Summary string `json:"summary"`
	// Posts counts its posts; Share is that over all posts about the topic; New24h counts the latest day's.
	Posts    int64            `json:"posts"`
	Share    float64          `json:"share"`
	New24h   int64            `json:"new_24h"`
	Evidence []PublicEvidence `json:"evidence"`
}

// PublicTopic is the topic page.
type PublicTopic struct {
	PublicTopicCard
	CreatedAt   string               `json:"created_at"`
	Timeline    []PublicTimelineStep `json:"timeline"`
	StoryEvents []PublicStoryEvent   `json:"story_events"`
	Entities    []string             `json:"entities"`
	// RiskReason is one sentence on what could turn into a media risk; null on topics written before it existed.
	RiskReason *string                `json:"risk_reason"`
	Guidance   *PublicGuidance        `json:"guidance"`
	Dynamics   *PublicDynamics        `json:"dynamics"`
	Trends     []PublicTrendPeriod    `json:"trends"`
	Daily      []PublicDailyCount     `json:"daily"`
	Lifecycle  []PublicLifecyclePoint `json:"lifecycle"`
	Evidence   []PublicEvidence       `json:"evidence"`
	Comments   []PublicComment        `json:"comments"`
	Related    []PublicTopicLink      `json:"related"`
	// Facets are the parts of a large topic, most posts first; empty for topics that have none.
	Facets     []PublicFacet    `json:"facets"`
	RedirectTo *PublicTopicLink `json:"redirect_to"`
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
