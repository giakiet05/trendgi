// Package analytics serves the read-only topic and trend snapshot the user dashboard renders.
//
// The Processor writes topics, observations and trends; the Backend only reads them here.
package analytics

import (
	"errors"
	"time"
)

// ErrDatabaseUnavailable marks transient MongoDB failures.
var ErrDatabaseUnavailable = errors.New("database unavailable")

// ErrTopicNotFound marks a missing topic record.
var ErrTopicNotFound = errors.New("topic not found")

// ErrInvalidTopicDomain marks an unsupported manual domain value.
var ErrInvalidTopicDomain = errors.New("invalid topic domain")

// TopicDomain is the subject area of a topic (plan v0.9.1 section 3.13, ADR-0047).
type TopicDomain string

// Domains chosen by Kiet on 06/12/2026: seven areas plus OTHER; codes match the processor and apps/web.
const (
	TopicDomainNews          TopicDomain = "NEWS"
	TopicDomainDrama         TopicDomain = "DRAMA"
	TopicDomainEconomy       TopicDomain = "ECONOMY"
	TopicDomainTech          TopicDomain = "TECH"
	TopicDomainEntertainment TopicDomain = "ENTERTAINMENT"
	TopicDomainSports        TopicDomain = "SPORTS"
	TopicDomainLifestyle     TopicDomain = "LIFESTYLE"
	TopicDomainOther         TopicDomain = "OTHER"
)

// IsValid reports whether d is one of the eight domains.
func (d TopicDomain) IsValid() bool {
	switch d {
	case TopicDomainNews, TopicDomainDrama, TopicDomainEconomy, TopicDomainTech, TopicDomainEntertainment,
		TopicDomainSports, TopicDomainLifestyle, TopicDomainOther:
		return true
	}
	return false
}

// TopicDomainOverride records a human override of the LLM-derived topic domain.
type TopicDomainOverride struct {
	Value     TopicDomain `json:"value"`
	UpdatedAt string      `json:"updated_at"`
}

// TopicDomainUpdate is returned by `PATCH /api/v1/admin/analytics/topics/:id/domain`.
type TopicDomainUpdate struct {
	TopicID        string               `json:"topic_id"`
	DomainOverride *TopicDomainOverride `json:"domain_override"`
}

// Snapshot mirrors the dashboard's analytical contracts (apps/admin-web/src/data/contracts.ts).
type Snapshot struct {
	Topics    []Topic `json:"topics"`
	Trends    []Trend `json:"trends"`
	Items     []Item  `json:"items"`
	UpdatedAt *string `json:"updated_at"`
}

// Topic is one story tracked across runs: its identity, name and domain are written once and never change on their own.
type Topic struct {
	ID string `json:"id"`
	// Name is the locked generated name, or the title of the most central post until the topic was described.
	Name string `json:"name"`
	// NameOverride is a user-written name shown instead of the generated one; null when none.
	NameOverride *string `json:"name_override"`
	// Subject and Matter are the topic's fixed identity: who or what it is about, and which matter; null until described.
	Subject *string `json:"subject"`
	Matter  *string `json:"matter"`
	// Domain is the locked subject area; null until described.
	Domain *string `json:"domain"`
	// DomainOverride is a human domain override; null when following the generated one.
	DomainOverride *TopicDomainOverride `json:"domain_override"`
	// Confirmed is true once the model accepted a cluster of the topic as one story. Topics created while the model
	// was off stay unconfirmed until it reads them.
	Confirmed bool `json:"confirmed"`
	// Archived marks a topic of the pipeline before this one: it can be read but never continues.
	Archived  bool   `json:"archived"`
	CreatedAt string `json:"created_at"`
	// LastSeenAt is the evaluation time of the last run that continued the topic.
	LastSeenAt string `json:"last_seen_at"`
	// LastRunID identifies the latest pipeline run that matched this topic.
	LastRunID string `json:"last_run_id,omitempty"`
	// StaleUnanalyzed is true when a live topic has no LLM analysis and did not appear in the latest completed run.
	StaleUnanalyzed bool `json:"stale_unanalyzed,omitempty"`
	// LifecycleStatus is ACTIVE, DORMANT or ARCHIVED (plan v0.7 section 3.1).
	LifecycleStatus *string `json:"lifecycle_status"`
	// Size and Sources describe the topic's cluster in its latest run.
	Size    int64            `json:"size"`
	Sources map[string]int64 `json:"sources"`
	// Clusters counts the clusters of the latest run that continued the topic.
	Clusters int64 `json:"clusters"`
	// Daily counts every post of the topic per publication day (Asia/Ho_Chi_Minh), oldest first.
	Daily []DailyCount `json:"daily"`
	// RepresentativeIDs are items nearest the topic centre, SampleIDs random members, AnchorIDs the posts its identity
	// was written from.
	RepresentativeIDs []string           `json:"representative_ids"`
	SampleIDs         []string           `json:"sample_ids"`
	AnchorIDs         []string           `json:"anchor_ids"`
	Observations      []TopicObservation `json:"observations"`
	// Analysis is the latest content written by ANALYZE_TOPICS; null until the topic has been described.
	Analysis *TopicAnalysis `json:"analysis"`
	// Events lists every development of the story, oldest first.
	Events []StoryEvent `json:"events"`
	// DeletedEvents lists the developments a user deleted; no reader but this page sees them.
	DeletedEvents []StoryEvent `json:"deleted_events"`
	// Facets are the parts of a large topic, in the order they were named; empty for topics that have none.
	Facets []TopicFacet `json:"facets"`
	// FacetsKind tells what came of looking for parts: EVENT (divided), INCIDENT (a single story), UNSETTLED (the LLM
	// answers did not settle it), UNANSWERED (the LLM calls failed) or NOT_ASKED (never looked at, mostly for having too few
	// posts). It is null for topics looked at before the outcome was stored.
	FacetsKind *string `json:"facets_kind"`
	// FacetsOtherSize counts posts about the topic that fit none of its parts, FacetsOffTopicSize those not about it.
	FacetsOtherSize    int64 `json:"facets_other_size"`
	FacetsOffTopicSize int64 `json:"facets_off_topic_size"`
	// Hidden is set when a user hid the topic; hidden topics are still returned and the dashboard filters them.
	Hidden *TopicHidden `json:"hidden"`
	// Removed is set when REVIEW_TOPICS took the topic down or merged it into another one.
	Removed *TopicRemoval `json:"removed"`
	// ReanalyzeRequestedAt is set while a user's reanalysis request waits for the next run.
	ReanalyzeRequestedAt *string `json:"reanalyze_requested_at"`
	// EmbeddingModel is the readable `model@revision` whose vectors the topic's centroid uses (plan v0.8 3.18).
	EmbeddingModel *string `json:"embedding_model"`
	// Engagement aggregates views, interactions, per-platform breakdown and top posts (plan v0.9.8 3.1).
	Engagement *EngagementSummary `json:"engagement"`
	// Dynamics tells how the topic spreads: windows, channels, platforms, concentration.
	Dynamics map[string]any `json:"dynamics"`
	// TopComments lists up to 10 anonymized top comments of the topic's posts (plan v0.9.8 3.9).
	TopComments []PostComment `json:"top_comments"`
}

// TopicFacet is one part of a large topic, such as a team in a football season. Its name and description never change.
type TopicFacet struct {
	ID          string `json:"id"`
	Name        string `json:"name"`
	Description string `json:"description"`
	// Summary tells the latest news of the part; null until it has enough posts, and readers do not see it before.
	Summary *string `json:"summary"`
	Size    int64   `json:"size"`
	// Share is Size over all posts about the topic; New24h counts those published in the 24 hours before the last run.
	Share      float64 `json:"share"`
	New24h     int64   `json:"new_24h"`
	LastSeenAt *string `json:"last_seen_at"`
	// RepresentativeIDs are its most popular items, one per platform; only the topic page has them.
	RepresentativeIDs []string `json:"representative_ids"`
}

// TopicAnalysis is the latest content of a topic. The labels carry no probability: the dashboard shows words only.
type TopicAnalysis struct {
	Summary       *string        `json:"summary"`
	Entities      []string       `json:"entities"`
	SelectedPosts []SelectedPost `json:"selected_posts"`
	// Development is one sentence on the latest development, shown under the name.
	Development      *string           `json:"development"`
	Marketing        *AudienceGuidance `json:"marketing"`
	SocialManagement *AudienceGuidance `json:"social_management"`
	// Sentiment is POSITIVE, NEUTRAL or NEGATIVE; Risk is LOW, MEDIUM or HIGH. Both are null until judged.
	Sentiment *string `json:"sentiment"`
	Risk      *string `json:"risk"`
	// RiskReason is one sentence on what could turn into a media risk; null for content written before it existed.
	RiskReason *string `json:"risk_reason"`
	// ReviewStatus is OK, PENDING, FAILED or REFUSED: whether the labels belong to the current content.
	ReviewStatus *string `json:"review_status"`
	Model        string  `json:"model"`
	AnalyzedAt   string  `json:"analyzed_at"`
}

// SelectedPost is a post the writer picked to represent the story, with a short Vietnamese title for posts without one.
type SelectedPost struct {
	ItemID       string `json:"item_id"`
	Source       string `json:"source"`
	DisplayTitle string `json:"display_title"`
}

// DailyCount is the number of a topic's member documents published on one local day, per source.
type DailyCount struct {
	Date   string           `json:"date"`
	Counts map[string]int64 `json:"counts"`
}

// TopicObservation holds the numbers of a topic at one run, and the state of its trend when one was open.
type TopicObservation struct {
	ID string `json:"id"`
	At string `json:"at"`
	// Posts24h and PreviousPosts24h count posts published in the last 24 hours and the 24 hours before.
	Posts24h         int64            `json:"posts_24h"`
	PreviousPosts24h int64            `json:"previous_posts_24h"`
	Channels24h      int64            `json:"channels_24h"`
	Sources24h       map[string]int64 `json:"sources_24h"`
	// Posts counts every post of the topic in the analysis window.
	Posts int64 `json:"posts"`
	// DownSources names the sources that were down at this run, with NO_CRAWL or LOW_VOLUME.
	DownSources map[string]string `json:"down_sources"`
	// TrendID and TrendStatus describe the open trend; null while the topic had none.
	TrendID     *string `json:"trend_id"`
	TrendStatus *string `json:"trend_status"`
	// LowStreak counts consecutive runs below the closing level.
	LowStreak *int64 `json:"low_streak"`
	// Opening tells why a trend opened or did not; null while a trend was open already or opening was blocked.
	Opening *TrendOpening `json:"opening"`
}

// TrendOpening is the opening rule applied to a topic at one run.
type TrendOpening struct {
	Opens bool `json:"opens" bson:"opens"`
	// Reason is `confirmed` or `growing` when it opened, otherwise the first rule that failed.
	Reason    string   `json:"reason" bson:"reason"`
	Threshold int64    `json:"threshold" bson:"threshold"`
	Growth    *float64 `json:"growth" bson:"growth"`
}

// AudienceGuidance holds one audience's stance, rationale and concrete actions (plan v0.9 3.20).
type AudienceGuidance struct {
	Stance    *string  `json:"stance" bson:"stance"`
	Rationale *string  `json:"rationale" bson:"rationale"`
	Actions   []string `json:"actions" bson:"actions"`
}

// Trend is one period in which a topic was hot. It holds numbers only: its name and content are the topic's.
type Trend struct {
	ID      string `json:"id"`
	TopicID string `json:"topic_id"`
	// Name, Summary, Domain, Sentiment and Risk are read from the topic.
	Name      string  `json:"name"`
	Summary   *string `json:"summary"`
	Domain    *string `json:"domain"`
	Sentiment *string `json:"sentiment"`
	Risk      *string `json:"risk"`
	// Status is EMERGING, RISING, FALLING, ENDED or DISMISSED.
	Status    string `json:"status"`
	StartedAt string `json:"started_at"`
	UpdatedAt string `json:"updated_at"`
	// ObservedAt is the evaluation time of the last run that updated the trend.
	ObservedAt *string `json:"observed_at"`
	EndedAt    *string `json:"ended_at"`
	// EndReason is COOLED_DOWN, TOPIC_HIDDEN, TOPIC_REMOVED or TOPIC_MERGED; OpenReason is `confirmed` or `growing`.
	EndReason        *string          `json:"end_reason"`
	OpenReason       *string          `json:"open_reason"`
	OpenThreshold    *int64           `json:"open_threshold"`
	Posts24h         int64            `json:"posts_24h"`
	PreviousPosts24h int64            `json:"previous_posts_24h"`
	Channels24h      int64            `json:"channels_24h"`
	Sources24h       map[string]int64 `json:"sources_24h"`
	PeakPosts        int64            `json:"peak_posts"`
	PeakAt           *string          `json:"peak_at"`
	LowStreak        int64            `json:"low_streak"`
	// Observations are the topic's observations while this trend was open, oldest first.
	Observations []TopicObservation `json:"observations"`
	// DismissedBy is "USER" when a human dismissed the trend; null otherwise.
	DismissedBy *string `json:"dismissed_by"`
	// Dismissal describes the user dismissal; null unless DismissedBy is "USER".
	Dismissal *TrendDismissal `json:"dismissal"`
	// Label is the human evaluation label; null when unlabelled.
	Label *TrendLabel `json:"label"`
}

// PostComment is one anonymized top comment of a topic's posts (plan v0.9.8 3.9).
// Author identity is never exposed.
type PostComment struct {
	ID          string  `json:"id"`
	ItemID      string  `json:"item_id"`
	Source      string  `json:"source"`
	Text        string  `json:"text"`
	Likes       *int64  `json:"likes"`
	PublishedAt *string `json:"published_at"`
	URL         string  `json:"url"`
}

// StoryEvent is one development of a topic's story, recorded once by the analysis that first saw it.
type StoryEvent struct {
	// ID names the development in the edit, delete and restore actions.
	ID string `json:"id"`
	// Date is the day the development happened (YYYY-MM-DD) per the posts; null when they do not say.
	Date *string `json:"date"`
	// Text is one Vietnamese sentence describing the development.
	Text string `json:"text"`
	// Major marks a turning point of the story.
	Major bool `json:"major"`
	// FirstSeenRunID is the run whose analysis recorded the event.
	FirstSeenRunID string `json:"first_seen_run_id"`
	// FirstSeenAt is the evaluation time of that run (RFC 3339).
	FirstSeenAt string `json:"first_seen_at"`
	// Original holds the recorded values of a development a user edited; null when nobody did.
	Original *EventValue `json:"original"`
}

// SourceEngagement aggregates post counts and observed engagement metrics for one platform (plan v0.9.8 3.1).
// Views and Interactions are nil (never 0) when a platform reports no such metrics (e.g. News).
type SourceEngagement struct {
	Posts            int64  `json:"posts" bson:"posts"`
	PostsWithMetrics int64  `json:"posts_with_metrics" bson:"posts_with_metrics"`
	Views            *int64 `json:"views" bson:"views"`
	Interactions     *int64 `json:"interactions" bson:"interactions"`
}

// EngagementSummary aggregates observed views, interactions, per-platform breakdown and top posts
// for a topic (plan v0.9.8 3.1).
type EngagementSummary struct {
	ViewsTotal        *int64                      `json:"views_total"`
	InteractionsTotal *int64                      `json:"interactions_total"`
	PostsTotal        int64                       `json:"posts_total"`
	PostsWithMetrics  int64                       `json:"posts_with_metrics"`
	BySource          map[string]SourceEngagement `json:"by_source"`
	TopItemIDs        []string                    `json:"top_item_ids"`
}

// Metrics is the dashboard's subset of an observed metrics snapshot.
type Metrics struct {
	Views    *int64 `json:"views" bson:"views"`
	Likes    *int64 `json:"likes" bson:"likes"`
	Comments *int64 `json:"comments" bson:"comments"`
	Shares   *int64 `json:"shares" bson:"shares"`
}

// MetricPoint is one observed metrics snapshot.
type MetricPoint struct {
	At      string  `json:"at"`
	Metrics Metrics `json:"metrics"`
}

// Discovery tells how an item was found.
type Discovery struct {
	Method string  `json:"method"`
	Target *string `json:"target"`
	Query  *string `json:"query"`
}

// Item is evidence content shown on trend and topic pages.
type Item struct {
	ID           string        `json:"id"`
	Source       string        `json:"source"`
	Title        *string       `json:"title"`
	Text         *string       `json:"text"`
	URL          string        `json:"url"`
	Author       string        `json:"author"`
	PublishedAt  *string       `json:"published_at"`
	CollectedAt  string        `json:"collected_at"`
	TopicID      *string       `json:"topic_id"`
	Observations []MetricPoint `json:"observations"`
	Discovery    Discovery     `json:"discovery"`
	Language     *string       `json:"language"`
}

// ErrTrendNotFound marks a missing trend record.
var ErrTrendNotFound = errors.New("trend not found")

// ErrActionConflict marks a manual action that does not apply to the subject's current state
// (dismissing an ended trend, restoring a trend the user did not dismiss, unhiding a visible topic).
var ErrActionConflict = errors.New("manual action conflicts with current state")

// ErrInvalidActionValue marks an unsupported reason, label value or an over-long note.
var ErrInvalidActionValue = errors.New("invalid manual action value")

// MaxActionNoteRunes bounds the free-text note attached to a manual action.
const MaxActionNoteRunes = 500

// TrendBlockDuration is how long the Processor must not open a new trend for a topic after a user dismissal.
const TrendBlockDuration = 7 * 24 * time.Hour

// HideReason explains why a user hid a topic.
type HideReason string

const (
	// HideReasonSpam marks commercial or spam clusters.
	HideReasonSpam HideReason = "SPAM"
	// HideReasonDuplicate marks a topic that repeats another one.
	HideReasonDuplicate HideReason = "DUPLICATE"
	// HideReasonOutOfScope marks a topic outside the monitored domain.
	HideReasonOutOfScope HideReason = "OUT_OF_SCOPE"
	// HideReasonOther marks any other reason, usually explained in the note.
	HideReasonOther HideReason = "OTHER"
)

// IsValid reports whether r is one of the allowed hide reasons.
func (r HideReason) IsValid() bool {
	return r == HideReasonSpam || r == HideReasonDuplicate || r == HideReasonOutOfScope || r == HideReasonOther
}

// DismissReason explains why a user dismissed a trend.
type DismissReason string

const (
	// DismissReasonFalseAlarm marks a detection that did not reflect real attention.
	DismissReasonFalseAlarm DismissReason = "FALSE_ALARM"
	// DismissReasonNotAnEvent marks attention that is real but not an event worth following.
	DismissReasonNotAnEvent DismissReason = "NOT_AN_EVENT"
	// DismissReasonDuplicate marks a trend that repeats another one.
	DismissReasonDuplicate DismissReason = "DUPLICATE"
	// DismissReasonOther marks any other reason, usually explained in the note.
	DismissReasonOther DismissReason = "OTHER"
)

// IsValid reports whether r is one of the allowed dismiss reasons.
func (r DismissReason) IsValid() bool {
	return r == DismissReasonFalseAlarm || r == DismissReasonNotAnEvent || r == DismissReasonDuplicate || r == DismissReasonOther
}

// TrendLabelValue is the human evaluation label of a trend, used as ground truth for detection quality.
type TrendLabelValue string

const (
	// TrendLabelConfirmed marks a trend the reviewer agrees is a real trend.
	TrendLabelConfirmed TrendLabelValue = "CONFIRMED"
	// TrendLabelFalseAlarm marks a trend the reviewer considers a false detection.
	TrendLabelFalseAlarm TrendLabelValue = "FALSE_ALARM"
)

// IsValid reports whether v is one of the allowed trend labels.
func (v TrendLabelValue) IsValid() bool {
	return v == TrendLabelConfirmed || v == TrendLabelFalseAlarm
}

// Trend status values the manual actions depend on.
const (
	// TrendStatusDismissed is the status a dismissed trend carries.
	TrendStatusDismissed = "DISMISSED"
	// TrendStatusEnded is a terminal status; ended trends cannot be dismissed.
	TrendStatusEnded = "ENDED"
	// DismissedByUser marks a trend dismissed by a human; the Processor never overwrites such trends.
	DismissedByUser = "USER"
)

// ActionSubject is the kind of record a manual action applies to.
type ActionSubject string

const (
	// ActionSubjectTopic marks an action on a topic.
	ActionSubjectTopic ActionSubject = "topic"
	// ActionSubjectTrend marks an action on a trend.
	ActionSubjectTrend ActionSubject = "trend"
)

// ActionKind names a manual action; every kind has an inverse (hide/unhide, dismiss/restore, set again).
type ActionKind string

const (
	// ActionHide hides a topic.
	ActionHide ActionKind = "hide"
	// ActionUnhide reverses ActionHide.
	ActionUnhide ActionKind = "unhide"
	// ActionSetDomain sets or clears a topic domain override.
	ActionSetDomain ActionKind = "set_domain"
	// ActionDismiss dismisses a trend.
	ActionDismiss ActionKind = "dismiss"
	// ActionRestore reverses ActionDismiss.
	ActionRestore ActionKind = "restore"
	// ActionLabel sets or clears a trend label.
	ActionLabel ActionKind = "label"
	// ActionReinstate brings back a topic REVIEW_TOPICS took down or merged.
	ActionReinstate ActionKind = "reinstate"
)

// TopicHidden records that a user hid a topic; the Processor and dashboard skip hidden topics.
type TopicHidden struct {
	Reason HideReason `json:"reason"`
	Note   string     `json:"note"`
	At     string     `json:"at"`
}

// TopicHiddenUpdate is returned by `POST /topics/:id/hide` and `POST /topics/:id/unhide`.
type TopicHiddenUpdate struct {
	TopicID string       `json:"topic_id"`
	Hidden  *TopicHidden `json:"hidden"`
}

// TrendDismissal records why and when a user dismissed a trend and the status it had before.
type TrendDismissal struct {
	Reason       DismissReason `json:"reason"`
	Note         string        `json:"note"`
	At           string        `json:"at"`
	StatusBefore string        `json:"status_before"`
}

// TrendDismissalUpdate is returned by `POST /trends/:id/dismiss` and `POST /trends/:id/restore`.
type TrendDismissalUpdate struct {
	TrendID     string          `json:"trend_id"`
	TopicID     string          `json:"topic_id"`
	Status      string          `json:"status"`
	DismissedBy *string         `json:"dismissed_by"`
	Dismissal   *TrendDismissal `json:"dismissal"`
	// TrendBlockedUntil is the topic's new trend block; null after a restore.
	TrendBlockedUntil *string `json:"trend_blocked_until"`
}

// TrendLabel is a human evaluation label on a trend.
type TrendLabel struct {
	Value TrendLabelValue `json:"value"`
	Note  string          `json:"note"`
	At    string          `json:"at"`
}

// TrendLabelUpdate is returned by `PUT /trends/:id/label`.
type TrendLabelUpdate struct {
	TrendID string      `json:"trend_id"`
	Label   *TrendLabel `json:"label"`
}

// ManualAction is one entry of the `manual_actions` history; Before and After hold the changed fields.
type ManualAction struct {
	ID        string         `json:"id"`
	Subject   ActionSubject  `json:"subject"`
	SubjectID string         `json:"subject_id"`
	Action    ActionKind     `json:"action"`
	Reason    *string        `json:"reason"`
	Note      string         `json:"note"`
	Before    map[string]any `json:"before"`
	After     map[string]any `json:"after"`
	At        string         `json:"at"`
}

// TrendLabelRow is one row of `GET /trend-labels.csv`.
type TrendLabelRow struct {
	TrendID    string
	TopicID    string
	Title      string
	Status     string
	Label      TrendLabelValue
	Note       string
	LabelledAt string
	Namespace  string
}

// TopicAnalysisRecord is one LLM analysis of a topic, kept in `topic_analyses` after `topics.analysis` is
// overwritten (plan v0.7 T4), so the dashboard can show how the story was told over time.
type TopicAnalysisRecord struct {
	RunID       string `json:"run_id" bson:"run_id"`
	EvaluatedAt string `json:"evaluated_at" bson:"-"`
	// Reason is why the topic was analyzed: "new", "members changed", "model changed" or "requested".
	Reason      string  `json:"reason" bson:"reason"`
	MemberCount int64   `json:"member_count" bson:"member_count"`
	Name        *string `json:"name" bson:"name"`
	Summary     *string `json:"summary" bson:"summary"`
	Domain      *string `json:"domain" bson:"domain"`
	Development *string `json:"development" bson:"development"`
	Sentiment   *string `json:"sentiment" bson:"sentiment"`
	Risk        *string `json:"risk" bson:"risk"`
	Model       *string `json:"model" bson:"model"`
}
