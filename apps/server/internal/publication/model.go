// Package publication decides which topics appear on the public site (Trend Gì, ADR-0046), lets admins
// approve, hide and pin them, and serves the read-only public API with an allowlisted DTO.
package publication

import (
	"errors"
	"fmt"
	"time"
)

// ErrTopicNotFound marks a topic that does not exist or is not live data.
var ErrTopicNotFound = errors.New("publication topic not found")

// ErrInvalidRules marks rules outside their allowed ranges.
var ErrInvalidRules = errors.New("invalid public site rules")

// ErrInvalidAction marks an admin action with missing or invalid input (for example an empty hide reason).
var ErrInvalidAction = errors.New("invalid publication action")

// ErrPinLimit marks a pin request when MaxPinned topics are already pinned.
var ErrPinLimit = errors.New("pinned topic limit reached")

// ErrDatabaseUnavailable marks storage failures the caller should report as 503.
var ErrDatabaseUnavailable = errors.New("publication database unavailable")

// MaxPinned is how many topics may be pinned to the top of the public ranking at once.
const MaxPinned = 3

// MaxReasonRunes bounds a hide reason.
const MaxReasonRunes = 500

// Mode is the admin decision stored on a topic.
type Mode string

const (
	// ModeAuto lets the rules decide; topics without a publication field are AUTO.
	ModeAuto Mode = "AUTO"
	// ModeApproved always publishes the topic.
	ModeApproved Mode = "APPROVED"
	// ModeHidden never publishes the topic.
	ModeHidden Mode = "HIDDEN"
)

// Placement is where a topic ends up after rules and admin decisions are applied.
type Placement string

const (
	// PlacementRanked shows the topic in public rankings, its page and the sitemap.
	PlacementRanked Placement = "RANKED"
	// PlacementArchiveOnly keeps the topic's page and archive entry but leaves it out of rankings.
	PlacementArchiveOnly Placement = "ARCHIVE_ONLY"
	// PlacementPending waits for an admin decision and is not public.
	PlacementPending Placement = "PENDING"
	// PlacementHidden is never public.
	PlacementHidden Placement = "HIDDEN"
)

// IsPublic reports whether visitors can open the topic's page.
func (p Placement) IsPublic() bool { return p == PlacementRanked || p == PlacementArchiveOnly }

// HighRiskPolicy decides what happens to an AUTO topic whose open trend is HIGH risk.
type HighRiskPolicy string

const (
	// HighRiskPublish publishes the topic immediately like lower-risk trends.
	HighRiskPublish HighRiskPolicy = "PUBLISH"
	// HighRiskQueue sends the topic to the review queue.
	HighRiskQueue HighRiskPolicy = "QUEUE"
	// HighRiskHide keeps the topic hidden without review.
	HighRiskHide HighRiskPolicy = "HIDE"
)

// DomainDrama is the domain code of plan v0.9.1 section 3.13 whose topics always need review.
const DomainDrama = "DRAMA"

// Rules decide what AUTO topics do; stored as one document and edited from the admin Rules tab.
type Rules struct {
	// HighRisk decides AUTO topics whose open trend is HIGH risk.
	HighRisk HighRiskPolicy `json:"high_risk" bson:"high_risk"`
	// ArchiveEnabled keeps topics whose trend ended on the archive pages.
	ArchiveEnabled bool `json:"archive_enabled" bson:"archive_enabled"`
	// ChannelNameMinFollowers is the follower count from which a social channel's name is shown.
	ChannelNameMinFollowers int64 `json:"channel_name_min_followers" bson:"channel_name_min_followers"`
	// UpdatedAt is when an admin last saved the rules; zero for defaults.
	UpdatedAt time.Time `json:"updated_at" bson:"updated_at"`
}

// DefaultRules are used until an admin saves rules (ADR-0046, public-web-plan phase 2).
func DefaultRules() Rules {
	return Rules{HighRisk: HighRiskPublish, ArchiveEnabled: true, ChannelNameMinFollowers: 100_000}
}

// Validate checks every rule is in range.
//
// @returns a wrapped ErrInvalidRules naming the first invalid field.
func (r Rules) Validate() error {
	switch {
	case r.HighRisk != HighRiskPublish && r.HighRisk != HighRiskQueue && r.HighRisk != HighRiskHide:
		return fmt.Errorf("%w: high_risk must be PUBLISH, QUEUE or HIDE", ErrInvalidRules)
	case r.ChannelNameMinFollowers < 0:
		return fmt.Errorf("%w: channel_name_min_followers must not be negative", ErrInvalidRules)
	}
	return nil
}

// Publication is the admin decision stored in `topics.publication`; only this package writes it.
type Publication struct {
	Mode         Mode      `json:"mode" bson:"mode"`
	Pinned       bool      `json:"pinned" bson:"pinned"`
	HiddenReason *string   `json:"hidden_reason" bson:"hidden_reason"`
	By           string    `json:"by" bson:"by"`
	At           time.Time `json:"at" bson:"at"`
}

// ModeOf returns the stored mode, AUTO when the topic has no decision.
func ModeOf(p *Publication) Mode {
	if p == nil || p.Mode == "" {
		return ModeAuto
	}
	return p.Mode
}

// TopicRecord is the slice of a live topic the publication rules and public DTO need.
type TopicRecord struct {
	ID               string
	Name             string
	NameOverride     *string
	AnalysisName     *string
	Summary          *string
	KeyPoints        []string
	Scope            *string
	Flagged          bool
	CategoryOverride *string
	Hidden           bool
	AbsorbedInto     *string
	// Domain is the effective domain: `domain_override`, then `analysis.domain`; nil for NOISE or unclassified topics.
	Domain      *string
	Keywords    []string
	Sources     map[string]int64
	CreatedAt   time.Time
	LastSeenAt  time.Time
	Lifecycle   *string
	LastRunID   string
	DocumentIDs []string
	Publication *Publication
	Engagement  *PublicEngagement
}

// DisplayName is the topic name admins see: manual override, then the LLM name, then the keyword name.
func (t TopicRecord) DisplayName() string {
	if t.NameOverride != nil && *t.NameOverride != "" {
		return *t.NameOverride
	}
	if t.AnalysisName != nil && *t.AnalysisName != "" {
		return *t.AnalysisName
	}
	return t.Name
}

// Category is EVENT, GENERAL, NOISE or UNANALYZED, with the human override first (same rule as the dashboard).
func (t TopicRecord) Category() string {
	if t.CategoryOverride != nil && *t.CategoryOverride != "" {
		return *t.CategoryOverride
	}
	if t.Scope == nil && !t.Flagged {
		return "UNANALYZED"
	}
	if t.Flagged {
		return "NOISE"
	}
	switch *t.Scope {
	case "NOISE", "COMMERCIAL", "CHITCHAT":
		return "NOISE"
	case "EVENT", "GENERAL":
		return *t.Scope
	}
	return "UNANALYZED"
}

// TrendRecord is the slice of a trend the public site needs.
type TrendRecord struct {
	ID              string
	TopicID         string
	Title           string
	Status          string
	CreatedAt       time.Time
	UpdatedAt       time.Time
	Waves           []WaveRecord
	Summary         *string
	Development     *string
	KeyEvents       []string
	StoryEvents     []StoryEventRecord
	Entities        []string
	SentimentChoice *string
	Sentiment       *PublicSentiment
	Risk            *string
	Guidance        *PublicGuidance
	Recommendations []string
	LatestScore     *PublicTrendScore
	Dynamics        *PublicDynamics
	PreTrendShare    *float64
	EndLevel         *float64
	EvidenceIDs      []string
	SelectedEvidence []CuratedEvidenceRecord
	Dismissed        bool
	FalseAlarm       bool
}

// CuratedEvidenceRecord is one LLM-curated representative post stored on `trends.analysis.selected_evidence`.
type CuratedEvidenceRecord struct {
	DocumentID   string
	Source       string
	DisplayTitle string
}

// StoryEventRecord is one deduplicated dated development stored on `trends.story_events`.
type StoryEventRecord struct {
	Date        *string
	Text        string
	Major       bool
	FirstSeenAt time.Time
}

// WaveRecord is one heating-up episode of a trend.
type WaveRecord struct {
	Wave      int64
	StartedAt time.Time
	PeakAt    *time.Time
}

// normalizeTrendStatus maps legacy PEAKED status strings to STABLE.
func normalizeTrendStatus(status string) string {
	if status == "PEAKED" {
		return "STABLE"
	}
	return status
}

// openStatuses are trend statuses of an episode that is still going on.
var openStatuses = map[string]bool{"CANDIDATE": true, "RISING": true, "STABLE": true, "PEAKED": true, "FALLING": true}

// IsOpen reports whether the trend is still going on and was not rejected by a human.
func (t TrendRecord) IsOpen() bool { return openStatuses[t.Status] && t.Usable() }

// Usable reports whether the trend may be shown: not dismissed and not labelled a false alarm.
func (t TrendRecord) Usable() bool { return !t.Dismissed && !t.FalseAlarm && t.Status != "DISMISSED" }

// EvidenceRecord is one content item behind a topic, read from its latest observation.
type EvidenceRecord struct {
	DocumentID   string
	ItemID       string
	Source       string
	URL          string
	Title        *string
	AnalysisText string
	PublishedAt  *string
	DisplayName  *string
	Followers    *int64
	Likes        *int64
	Comments     *int64
	Shares       *int64
	Reposts      *int64
}

// VolumePoint is the topic's item count at one evaluation.
type VolumePoint struct {
	At    time.Time
	Items int64
}

// Evaluations holds item counts per topic at the latest and the previous evaluation.
type Evaluations struct {
	At           time.Time
	PreviousAt   *time.Time
	Current      map[string]int64
	Previous     map[string]int64
	HasEvaluated bool
}
