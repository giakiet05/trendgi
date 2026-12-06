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
	CreatedAt  string            `json:"created_at"`
	KeyEvents  []string          `json:"key_events"`
	Entities   []string          `json:"entities"`
	Sentiment  *string           `json:"sentiment"`
	Waves      []PublicWave      `json:"waves"`
	Volume     []PublicPoint     `json:"volume"`
	Evidence   []PublicEvidence  `json:"evidence"`
	Comments   []PublicComment   `json:"comments"`
	Related    []PublicTopicLink `json:"related"`
	RedirectTo *PublicTopicLink  `json:"redirect_to"`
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
