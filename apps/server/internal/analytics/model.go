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

// ErrInvalidTopicCategory marks an unsupported manual category value.
var ErrInvalidTopicCategory = errors.New("invalid topic category")

// ErrInvalidTopicDomain marks an unsupported manual domain value.
var ErrInvalidTopicDomain = errors.New("invalid topic domain")

// TopicDomain is the subject area of a topic (plan v0.9.1 section 3.13, ADR-0047), independent of TopicCategory.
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

// TopicCategory is a user-facing topic bucket used to separate events, general subjects, and noise.
type TopicCategory string

const (
	// TopicCategoryEvent marks a specific event or news story happening at a particular time.
	TopicCategoryEvent TopicCategory = "EVENT"
	// TopicCategoryGeneral marks an ongoing general subject without a specific event.
	TopicCategoryGeneral TopicCategory = "GENERAL"
	// TopicCategoryNoise marks incoherent, commercial, or chit-chat clusters hidden from main lists.
	TopicCategoryNoise TopicCategory = "NOISE"
)

// IsValid reports whether c is one of the allowed manual topic categories.
func (c TopicCategory) IsValid() bool {
	return c == TopicCategoryEvent || c == TopicCategoryGeneral || c == TopicCategoryNoise
}

// TopicCategoryOverride records a human review override of the LLM-derived topic category.
type TopicCategoryOverride struct {
	Value     TopicCategory `json:"value"`
	UpdatedAt string        `json:"updated_at"`
}

// TopicCategoryUpdate is returned by `PATCH /api/v1/admin/analytics/topics/:id/category`.
type TopicCategoryUpdate struct {
	TopicID          string                 `json:"topic_id"`
	CategoryOverride *TopicCategoryOverride `json:"category_override"`
}

// Snapshot mirrors the dashboard's analytical contracts (apps/dashboard/src/data/contracts.ts).
type Snapshot struct {
	Topics    []Topic `json:"topics"`
	Trends    []Trend `json:"trends"`
	Items     []Item  `json:"items"`
	UpdatedAt *string `json:"updated_at"`
}

// Keyword is one c-TF-IDF term of a topic.
type Keyword struct {
	Term   string  `json:"term" bson:"term"`
	Weight float64 `json:"weight" bson:"weight"`
}

// Topic is a semantic cluster tracked across runs.
type Topic struct {
	ID        string    `json:"id"`
	Name      string    `json:"name"`
	CreatedAt string    `json:"created_at"`
	Keywords  []Keyword `json:"keywords"`
	Size      int64     `json:"size"`
	// Sources counts the topic's member documents per source in its latest clustering run.
	Sources map[string]int64 `json:"sources"`
	// Daily counts member documents per publication day (Asia/Ho_Chi_Minh), oldest first.
	Daily []DailyCount `json:"daily"`
	// RepresentativeIDs are items nearest the topic centre; SampleIDs are random members.
	RepresentativeIDs []string           `json:"representative_ids"`
	SampleIDs         []string           `json:"sample_ids"`
	Observations      []TopicObservation `json:"observations"`
	// Analysis is the ANALYZE_TOPICS result; null until the topic has been analyzed.
	Analysis *TopicAnalysis `json:"analysis"`
	// CategoryOverride is a human review override (EVENT, GENERAL, NOISE); null when following the LLM.
	CategoryOverride *TopicCategoryOverride `json:"category_override"`
	// DomainOverride is a human domain override; null when following the LLM. Readers show no domain while the
	// effective category is NOISE (ADR-0047).
	DomainOverride *TopicDomainOverride `json:"domain_override"`
	// Hidden is set when a user hid the topic; hidden topics are still returned and the dashboard filters them.
	Hidden *TopicHidden `json:"hidden"`
	// NameOverride is a user-written name shown instead of the generated one; null when none.
	NameOverride *string `json:"name_override"`
	// ReanalyzeRequestedAt is set while a user's reanalysis request waits for the next run.
	ReanalyzeRequestedAt *string `json:"reanalyze_requested_at"`
	// LastSeenAt is the evaluation time of the last run that continued the topic.
	LastSeenAt string `json:"last_seen_at"`
	// LifecycleStatus is ACTIVE, DORMANT or ARCHIVED (plan v0.7 section 3.1); null until a run with
	// topic lifecycles has matched the topic's namespace.
	LifecycleStatus *string `json:"lifecycle_status"`
	// AbsorbedInto names the topic that took this topic's items when no cluster continued it (plan v0.9.1 3.7);
	// null unless the processor marked the topic as an absorbed duplicate.
	AbsorbedInto *TopicAbsorbed `json:"absorbed_into"`
	// JoinedClusters counts the extra clusters of the latest run that joined the topic (split parts, v0.7 round 3).
	JoinedClusters int64 `json:"joined_clusters"`
	// EmbeddingModel is the readable `model@revision` whose vectors the topic's centroid uses (plan v0.8 3.18);
	// null for topics created before v0.8 until backfill-embedding-model runs.
	EmbeddingModel *string `json:"embedding_model"`
	// Engagement aggregates views, interactions, per-platform breakdown and top posts (plan v0.9.8 3.1);
	// null until the processor evaluates the topic with v0.9.8+.
	Engagement *EngagementSummary `json:"engagement"`
}

// TopicAbsorbed links a duplicate topic to the topic its items moved into (plan v0.9.1 3.7, ADR-0044).
type TopicAbsorbed struct {
	// TopicID is the topic that holds most of this topic's latest items.
	TopicID string `json:"topic_id"`
	// RunID is the run that marked the topic absorbed.
	RunID string `json:"run_id"`
	// Share is the fraction of this topic's latest items now in TopicID.
	Share float64 `json:"share"`
}

// TopicAnalysis is the LLM view of a topic: a Vietnamese name, detailed summary and key points (Responses API)
// and coherence and scope judgements with per-choice probabilities (Decisions API).
type TopicAnalysis struct {
	// Name and Summary are null when the model refused or the output was incomplete.
	Name      *string  `json:"name"`
	Summary   *string  `json:"summary"`
	KeyPoints []string `json:"key_points"`
	// Coherence is COHERENT, MIXED or INCOHERENT; null when the question was refused.
	Coherence              *string            `json:"coherence"`
	CoherenceProbabilities map[string]float64 `json:"coherence_probabilities"`
	// Scope is EVENT, GENERAL or NOISE (COMMERCIAL or CHITCHAT on analyses before topic-analysis-v5); null when the question was refused.
	Scope *string `json:"scope"`
	// Domain is the LLM's subject area (plan v0.9.1 3.13), stored for every scope; null on analyses before
	// topic-analysis-v9 or when the question was refused.
	Domain              *string            `json:"domain"`
	DomainProbabilities map[string]float64 `json:"domain_probabilities"`
	// Flagged marks a likely incoherent cluster (P(INCOHERENT) above the worker threshold); null when unknown.
	Flagged    *bool  `json:"flagged"`
	Model      string `json:"model"`
	AnalyzedAt string `json:"analyzed_at"`
}

// DailyCount is the number of a topic's member documents published on one local day, per source.
type DailyCount struct {
	Date   string           `json:"date"`
	Counts map[string]int64 `json:"counts"`
}

// TopicObservation is one Evaluate Topic result.
type TopicObservation struct {
	ID               string   `json:"id"`
	At               string   `json:"at"`
	Status           string   `json:"status"`
	EnoughData       string   `json:"enough_data"`
	Direction        string   `json:"direction"`
	Items            int64    `json:"items"`
	Authors          *int64   `json:"authors"`
	Platforms        int64    `json:"platforms"`
	OutsideSeedRatio *float64 `json:"outside_seed_ratio"`
	Reasons          []string `json:"reasons"`
	Coverage string `json:"coverage"`
	// Share24h is the topic's 24h rolling share at this observation; null on older observations or v1 runs.
	Share24h *float64 `json:"share_24h,omitempty"`
	// Detection is the v0.3 trend detection result; null on observations written before v0.3.
	Detection *Detection `json:"detection"`
}

// Detection is whether a topic drew unusual attention at T: its count against the same window on
// earlier days, as a Poisson z-score, plus the gates it had to pass.
type Detection struct {
	Decision        string            `json:"decision" bson:"decision"`
	Z               *float64          `json:"z" bson:"z"`
	Items           int64             `json:"items" bson:"items"`
	Expected        *float64          `json:"expected" bson:"expected"`
	BaselineWindows []*int64          `json:"baseline_windows" bson:"baseline_windows"`
	Channels        int64             `json:"channels" bson:"channels"`
	Spread          *float64          `json:"spread" bson:"spread"`
	Gates           map[string]string `json:"gates" bson:"gates"`
	Reasons         []string          `json:"reasons" bson:"reasons"`
	WindowHours     int64             `json:"window_hours" bson:"window_hours"`
}

// SentimentBreakdown holds the Decisions API probability distribution across sentiment classes.
type SentimentBreakdown struct {
	Positive float64 `json:"positive" bson:"positive"`
	Neutral  float64 `json:"neutral" bson:"neutral"`
	Negative float64 `json:"negative" bson:"negative"`
}

// AudienceGuidance holds one audience's Decisions stance, rationale, and concrete actions (plan v0.9 3.20).
type AudienceGuidance struct {
	Stance        *string            `json:"stance" bson:"stance"`
	Probabilities map[string]float64 `json:"probabilities" bson:"probabilities"`
	Rationale     *string            `json:"rationale" bson:"rationale"`
	Actions       []string           `json:"actions" bson:"actions"`
}

// TrendGuidance separates actionable guidance for marketing teams and social/public-opinion managers.
type TrendGuidance struct {
	Marketing        *AudienceGuidance `json:"marketing" bson:"marketing"`
	SocialManagement *AudienceGuidance `json:"social_management" bson:"social_management"`
}

// TrendAnalysis is the ANALYZE_TRENDS LLM briefing: development line, summary, timeline,
// entities, actionable recommendations (Responses API) and sentiment/risk probabilities (Decisions API).
type TrendAnalysis struct {
	// Title is the trend's name at this analysis: its topic's name since plan v0.9.1 3.17, an LLM headline before.
	Title *string `json:"title"`
	// Development is one sentence on the latest development, shown under the name; null on analyses before v0.9.1.
	Development *string             `json:"development"`
	Summary     *string             `json:"summary"`
	KeyEvents   []string            `json:"key_events"`
	Entities    []string            `json:"entities"`
	Sentiment   *SentimentBreakdown `json:"sentiment"`
	// SentimentChoice is the winning sentiment (POSITIVE, NEUTRAL, NEGATIVE); null on analyses without it.
	SentimentChoice   *string            `json:"sentiment_choice"`
	Risk              *string            `json:"risk"`
	RiskProbabilities map[string]float64 `json:"risk_probabilities"`
	// OnStory is the Decisions API verdict on whether evidence still follows the locked story
	// (ON_STORY, DRIFTED, ABSORBED); null on first analysis or pre-ADR-0039 analyses.
	OnStory *string `json:"on_story"`
	// OnStoryProbabilities holds the Decisions API probability distribution for OnStory; empty when unjudged.
	OnStoryProbabilities map[string]float64 `json:"on_story_probabilities"`
	Recommendations      []string           `json:"recommendations"`
	// Guidance separates Marketing and Social Management stances, rationales, and actions (plan v0.9 3.20); null on older analyses.
	Guidance    *TrendGuidance `json:"guidance"`
	Model       string         `json:"model"`
	GeneratedAt string         `json:"generated_at"`
}

// Trend is one attention episode of a topic.
type Trend struct {
	ID           string             `json:"id"`
	TopicID      string             `json:"topic_id"`
	Title        string             `json:"title"`
	Status       string             `json:"status"`
	CreatedAt    string             `json:"created_at"`
	UpdatedAt    string             `json:"updated_at"`
	Observations []TrendObservation `json:"observations"`
	EvidenceIDs  []string           `json:"evidence_ids"`
	// Analysis is the ANALYZE_TRENDS result; null until the trend has been analyzed.
	Analysis *TrendAnalysis `json:"analysis"`
	// Wave is the current attention wave (lifecycle v2, ADR-0019); 1 on trends written before v2.
	Wave int64 `json:"wave"`
	// Waves lists every wave oldest first; empty on trends written before v2.
	Waves []TrendWave `json:"waves"`
	// Share24h is the topic's 24h rolling share of collected documents at the latest evaluation;
	// null before v2 or when the share could not be computed.
	Share24h *float64 `json:"share_24h"`
	// PreTrendShare is the 24h share frozen when the trend opened (lifecycle v2); null on older trends.
	PreTrendShare *float64 `json:"pre_trend_share"`
	// EndLevel is the effective 24h share threshold below which FALLING counts toward ENDED; null on older trends.
	EndLevel *float64 `json:"end_level,omitempty"`
	// DipThreshold is the 24h share threshold below which RISING/STABLE moves to FALLING; null on older trends.
	DipThreshold *float64 `json:"dip_threshold,omitempty"`
	// Dynamics answers the spread questions (v0.5 round 3): windows, channels, platforms, concentration; null on older trends.
	Dynamics map[string]any `json:"dynamics"`
	// TitleOverride is a user-written title shown instead of the generated one; null when none.
	TitleOverride *string `json:"title_override"`
	// ReanalyzeRequestedAt is set while a user's reanalysis request waits for the next run.
	ReanalyzeRequestedAt *string `json:"reanalyze_requested_at"`
	// DismissedBy is "USER" when a human dismissed the trend; null otherwise.
	DismissedBy *string `json:"dismissed_by"`
	// Dismissal describes the user dismissal; null unless DismissedBy is "USER".
	Dismissal *TrendDismissal `json:"dismissal"`
	// LatestScore is the TrendScore of the latest evaluation (plan v0.8 3.5); null before v0.8.
	LatestScore *TrendScore `json:"latest_score"`
	// Episode counts posts, platforms and channels over the whole episode; null on trends evaluated before 01/12/2026.
	Episode *TrendEpisode `json:"episode"`
	// Label is the human evaluation label; null when unlabelled.
	Label *TrendLabel `json:"label"`
	// TopicAtOpen is the topic as it was when the trend opened (plan v0.7 T3); null on older trends.
	TopicAtOpen *TopicAtOpen `json:"topic_at_open"`
	// StoryEvents is the trend's merged development timeline, oldest first (plan v0.9.1 3.18); empty on older trends.
	StoryEvents []StoryEvent `json:"story_events"`
	// Engagement aggregates views, interactions, per-platform breakdown and top posts of the episode (plan v0.9.8 3.1);
	// null on trends evaluated before v0.9.8.
	Engagement *EngagementSummary `json:"engagement"`
	// TopComments lists up to 10 anonymized top comments from the trend's evidence posts (plan v0.9.8 3.9).
	TopComments []TrendComment `json:"top_comments"`
}

// TrendComment is one anonymized top comment sampled from a trend's evidence posts (plan v0.9.8 3.9).
// Author identity is never exposed.
type TrendComment struct {
	ID          string  `json:"id"`
	ItemID      string  `json:"item_id"`
	Source      string  `json:"source"`
	Text        string  `json:"text"`
	Likes       *int64  `json:"likes"`
	PublishedAt *string `json:"published_at"`
	URL         string  `json:"url"`
}

// StoryEvent is one development of a trend's story, recorded once by the analysis that first saw it.
type StoryEvent struct {
	// Date is the day the development happened (YYYY-MM-DD) per the evidence posts; null when they do not say.
	Date *string `json:"date"`
	// Text is one Vietnamese sentence describing the development.
	Text string `json:"text"`
	// FirstSeenRunID is the run whose analysis recorded the event.
	FirstSeenRunID string `json:"first_seen_run_id"`
	// FirstSeenAt is the evaluation time of that run (RFC 3339).
	FirstSeenAt string `json:"first_seen_at"`
}

// TopicAtOpen is the snapshot of a trend's topic at opening: topics keep changing name and scope as
// their members change, so the version that trended is kept with the trend.
type TopicAtOpen struct {
	// Name is the LLM name of the topic, or its keyword name when it was not analyzed yet.
	Name *string `json:"name" bson:"name"`
	// Summary is the LLM summary; null when the topic was not analyzed yet.
	Summary *string `json:"summary" bson:"summary"`
	// Scope is the scope detection used (a user's category wins); null when not analyzed.
	Scope *string `json:"scope" bson:"scope"`
}

// TrendWave is one heating-up episode of a trend: when it started, when and how high it peaked.
type TrendWave struct {
	Wave      int64   `json:"wave"`
	StartedAt string  `json:"started_at"`
	PeakAt    *string `json:"peak_at"`
	PeakShare float64 `json:"peak_share"`
}

// TrendObservation is the detection snapshot and lifecycle status of a trend at one evaluation time.
type TrendObservation struct {
	At        string           `json:"at"`
	Status    string           `json:"status"`
	Detection *Detection       `json:"detection"`
	Items     int64            `json:"items"`
	Sources   map[string]int64 `json:"sources"`
	Reasons   []string         `json:"reasons"`
	// Wave is the trend's wave at this evaluation; 1 on observations written before lifecycle v2.
	Wave int64 `json:"wave"`
	// Share24h is the topic's 24h rolling share at this evaluation; null before lifecycle v2.
	Share24h *float64 `json:"share_24h"`
	// Score is the TrendScore with its components at this evaluation (plan v0.8 3.5); null before v0.8.
	Score *TrendScore `json:"score"`
}

// ScoreWeights records the component weights used when computing a TrendScore (plan v0.9.8 3.3).
type ScoreWeights struct {
	Burst      *float64 `json:"burst" bson:"burst"`
	Velocity   *float64 `json:"velocity" bson:"velocity"`
	Spread     *float64 `json:"spread" bson:"spread"`
	Coverage   *float64 `json:"coverage" bson:"coverage"`
	Engagement *float64 `json:"engagement" bson:"engagement"`
}

// TrendScore is the 0-100 ranking score of docs/trend.md section 12 and its components (each 0-1 or null).
type TrendScore struct {
	Score      *float64      `json:"score" bson:"score"`
	Burst      *float64      `json:"burst" bson:"burst"`
	Velocity   *float64      `json:"velocity" bson:"velocity"`
	Spread     *float64      `json:"spread" bson:"spread"`
	Coverage   *float64      `json:"coverage" bson:"coverage"`
	Engagement *float64      `json:"engagement" bson:"engagement"`
	Weights    *ScoreWeights `json:"weights,omitempty" bson:"weights"`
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
// for a topic or trend episode (plan v0.9.8 3.1).
type EngagementSummary struct {
	ViewsTotal        *int64                      `json:"views_total"`
	InteractionsTotal *int64                      `json:"interactions_total"`
	PostsTotal        int64                       `json:"posts_total"`
	PostsWithMetrics  int64                       `json:"posts_with_metrics"`
	BySource          map[string]SourceEngagement `json:"by_source"`
	TopItemIDs        []string                    `json:"top_item_ids"`
}

// TrendEpisode is the activity of a whole trend episode, from the window that opened it to the latest evaluation.
type TrendEpisode struct {
	Items    int            `json:"items" bson:"items"`
	Sources  map[string]int `json:"sources" bson:"sources"`
	Channels int            `json:"channels" bson:"channels"`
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
	// TrendStatusArchived is a terminal status; archived trends cannot be dismissed.
	TrendStatusArchived = "ARCHIVED"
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
	// ActionSetCategory sets or clears a topic category override.
	ActionSetCategory ActionKind = "set_category"
	// ActionSetDomain sets or clears a topic domain override.
	ActionSetDomain ActionKind = "set_domain"
	// ActionDismiss dismisses a trend.
	ActionDismiss ActionKind = "dismiss"
	// ActionRestore reverses ActionDismiss.
	ActionRestore ActionKind = "restore"
	// ActionLabel sets or clears a trend label.
	ActionLabel ActionKind = "label"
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
// overwritten (plan v0.7 T4), so the dashboard can show how a topic's name and scope changed.
type TopicAnalysisRecord struct {
	RunID       string `json:"run_id" bson:"run_id"`
	EvaluatedAt string `json:"evaluated_at" bson:"-"`
	// Reason is why the topic was analyzed: "new", "members changed" or "requested".
	Reason      string  `json:"reason" bson:"reason"`
	MemberCount int64   `json:"member_count" bson:"member_count"`
	Name        *string `json:"name" bson:"name"`
	Summary     *string `json:"summary" bson:"summary"`
	Scope       *string `json:"scope" bson:"scope"`
	Domain      *string `json:"domain" bson:"domain"`
	Coherence   *string `json:"coherence" bson:"coherence"`
	Flagged     *bool   `json:"flagged" bson:"flagged"`
	Model       *string `json:"model" bson:"model"`
}

// TrendAnalysisRecord is one LLM analysis of a trend, kept in `trend_analyses` after `trends.analysis` is
// overwritten (plan v0.9 3.17), so the dashboard can render the story timeline across runs.
type TrendAnalysisRecord struct {
	RunID       string `json:"run_id" bson:"run_id"`
	EvaluatedAt string `json:"evaluated_at" bson:"-"`
	// Reason is why the trend was analyzed: "new or changed" or "requested".
	Reason string `json:"reason" bson:"reason"`
	Status string `json:"status" bson:"status"`
	// ModelTitle is the headline the model wrote; null since plan v0.9.1 3.17, when trends took their topic's name.
	ModelTitle *string `json:"model_title" bson:"model_title"`
	Title      *string `json:"title" bson:"title"`
	// Development is the model's one-sentence latest development; null on analyses before plan v0.9.1 3.17.
	Development     *string  `json:"development" bson:"development"`
	Summary         *string  `json:"summary" bson:"summary"`
	KeyEvents       []string `json:"key_events" bson:"key_events"`
	SentimentChoice *string  `json:"sentiment_choice" bson:"sentiment_choice"`
	Risk            *string  `json:"risk" bson:"risk"`
	OnStory         *string  `json:"on_story" bson:"on_story"`
	Model           *string  `json:"model" bson:"model"`
}
