// Package publication decides which topics appear on the public site (Trend Gì, ADR-0046), lets admins
// approve, hide and pin them, and serves the read-only public API with an allowlisted DTO.
package publication

import (
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/ranking"
	"github.com/giakiet05/thesis/apps/server/internal/storyevents"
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
	// ChannelNameMinFollowers is the follower count from which a social channel's name is shown; 0 shows every name.
	ChannelNameMinFollowers int64 `json:"channel_name_min_followers" bson:"channel_name_min_followers"`
	// UpdatedAt is when an admin last saved the rules; zero for defaults.
	UpdatedAt time.Time `json:"updated_at" bson:"updated_at"`
}

// DefaultRules are used until an admin saves rules (ADR-0046, public-web-plan phase 2).
func DefaultRules() Rules {
	return Rules{HighRisk: HighRiskPublish, ArchiveEnabled: true}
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
	ID           string
	Name         string
	NameOverride *string
	Subject      *string
	Matter       *string
	Summary      *string
	Development  *string
	Entities     []string
	Events       []StoryEventRecord
	// EventEdits are the admin's edits, already applied to Events and Development.
	EventEdits []storyevents.Edit
	Sentiment  *string
	Risk       *string
	RiskReason *string
	Guidance   *PublicGuidance
	Dynamics   *PublicDynamics
	// SelectedPosts are the representative posts the LLM picked, best first.
	SelectedPosts []CuratedEvidenceRecord
	// Facets are the parts readers see, most posts first.
	Facets []FacetRecord
	Hidden bool
	// AbsorbedInto is the topic this one was merged into; its public links redirect there.
	AbsorbedInto *string
	// Domain is the effective domain: `domain_override`, then `domain`; nil when no LLM classified the topic.
	Domain      *string
	Sources     map[string]int64
	CreatedAt   time.Time
	LastSeenAt  time.Time
	DocumentIDs []string
	Publication *Publication
	Engagement  *PublicEngagement
}

// DisplayName is the topic name everyone sees: the manual override, then the locked name.
func (t TopicRecord) DisplayName() string {
	if t.NameOverride != nil && strings.TrimSpace(*t.NameOverride) != "" {
		return *t.NameOverride
	}
	return t.Name
}

// Written reports whether the topic has content to show on a page.
func (t TopicRecord) Written() bool { return t.Summary != nil && strings.TrimSpace(*t.Summary) != "" }

// TrendRecord is one period in which a topic was hot. Its name and content belong to the topic.
type TrendRecord struct {
	ID         string
	TopicID    string
	Status     string
	StartedAt  time.Time
	UpdatedAt  time.Time
	EndedAt    *time.Time
	PeakPosts  int64
	PeakAt     *time.Time
	Dismissed  bool
	FalseAlarm bool
}

// CuratedEvidenceRecord is one LLM-curated representative post stored on `topics.analysis.selected_posts`.
type CuratedEvidenceRecord struct {
	DocumentID   string
	Source       string
	DisplayTitle string
}

// FacetRecord is one part of a large topic stored on `topics.facets`.
type FacetRecord struct {
	ID          string   `bson:"id"`
	Name        string   `bson:"name"`
	Summary     *string  `bson:"summary"`
	Size        int64    `bson:"size"`
	Share       float64  `bson:"share"`
	New24h      int64    `bson:"new_24h"`
	DocumentIDs []string `bson:"representative_document_ids"`
}

// StoryEventRecord is one deduplicated dated development stored on `topics.events`.
type StoryEventRecord struct {
	Date        *string
	Text        string
	Major       bool
	FirstSeenAt time.Time
}

// Trend statuses written by the pipeline.
const (
	// statusEmerging is a trend in its first runs, before its direction is judged.
	statusEmerging = "EMERGING"
	statusRising   = "RISING"
	statusFalling  = "FALLING"
	statusEnded    = "ENDED"
)

// IsOpen reports whether the trend is still going on and was not rejected by a human.
func (t TrendRecord) IsOpen() bool {
	return (t.Status == statusEmerging || t.Status == statusRising || t.Status == statusFalling) && t.Usable()
}

// Usable reports whether the trend may be shown: not dismissed and not labelled a false alarm.
func (t TrendRecord) Usable() bool { return !t.Dismissed && !t.FalseAlarm && t.Status != "DISMISSED" }

// End is when the trend stopped: its recorded end, or its last update for one still open.
func (t TrendRecord) End() time.Time {
	if t.EndedAt != nil {
		return *t.EndedAt
	}
	return t.UpdatedAt
}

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

// Evaluations holds what the ranking reads per topic at the latest and the previous evaluation. PreviousAt is
// nil and Previous empty when that run did not store interactions yet: comparing ranks of two different scores would show
// moves nobody made.
type Evaluations struct {
	At           time.Time
	PreviousAt   *time.Time
	Current      map[string]ranking.Activity
	Previous     map[string]ranking.Activity
	HasEvaluated bool
}
