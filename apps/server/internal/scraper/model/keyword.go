package model

import (
	"math"
	"time"
)

// KeywordOriginType identifies who supplied a scraper keyword.
type KeywordOriginType string

const (
	// KeywordOriginUser identifies a keyword created through the public API.
	KeywordOriginUser KeywordOriginType = "USER"
	// KeywordOriginTopic identifies a keyword derived from a discovered Topic.
	KeywordOriginTopic KeywordOriginType = "TOPIC"
)

// KeywordOrigin preserves provenance; TopicID is nil for user-created keywords.
//
// TopicName is the topic's name when the keyword was approved (plan v0.9 section 3.8): topics are renamed by
// later analyses, while the keyword keeps the context it was approved in. Keywords approved before v0.9 have
// no stored name; listing fills it from the topic's current name.
type KeywordOrigin struct {
	Type      KeywordOriginType `bson:"type"`
	TopicID   *string           `bson:"topic_id"`
	TopicName *string           `bson:"topic_name,omitempty"`
}

// KeywordStopReason explains why the expiry sweep flagged or disabled a keyword.
type KeywordStopReason string

const (
	// KeywordStopTTL marks a keyword that outlived its time to live.
	KeywordStopTTL KeywordStopReason = "TTL"
	// KeywordStopTopicInactive marks a topic keyword whose topic left ACTIVE long enough ago.
	KeywordStopTopicInactive KeywordStopReason = "TOPIC_INACTIVE"
	// KeywordStopEmptyCrawls marks a topic keyword whose recent crawls pulled nothing into its topic.
	KeywordStopEmptyCrawls KeywordStopReason = "EMPTY_CRAWLS"
	// KeywordStopReplaced marks a topic keyword replaced by a newer keyword of the same topic.
	KeywordStopReplaced KeywordStopReason = "REPLACED"
	// KeywordStopManual marks a keyword an admin turned off.
	KeywordStopManual KeywordStopReason = "MANUAL"
	// KeywordStopArchived marks a keyword an admin explicitly moved to the archive.
	KeywordStopArchived KeywordStopReason = "ARCHIVED"
)

// ScraperKeyword is one normalized search query owned by a single source.
//
// The lifecycle fields are written by the keyword expiry sweep (ADR-0033); activating a keyword
// again through the API clears them and restarts its time to live at ActivatedAt.
type ScraperKeyword struct {
	ID        string        `bson:"_id"`
	Source    Source        `bson:"source"`
	Query     string        `bson:"query"`
	Origin    KeywordOrigin `bson:"origin"`
	IsActive  bool          `bson:"is_active"`
	CreatedAt time.Time     `bson:"created_at"`
	UpdatedAt time.Time     `bson:"updated_at"`
	// ActivatedAt is the last time the keyword was turned on; nil means CreatedAt.
	ActivatedAt *time.Time `bson:"activated_at,omitempty"`
	// ExpiresAt is an explicit end of life; for USER keywords it is the only expiry rule.
	ExpiresAt *time.Time `bson:"expires_at,omitempty"`
	// ArchivedAt marks when the keyword moved to the archive (plan v0.9 3.13); nil means active or manually disabled in the main list.
	ArchivedAt *time.Time `bson:"archived_at,omitempty"`
	// DisabledAt and DisabledReason record the sweep (or admin) turning the keyword off.
	DisabledAt     *time.Time        `bson:"disabled_at,omitempty"`
	DisabledReason KeywordStopReason `bson:"disabled_reason,omitempty"`
	// FlaggedReason is set instead of disabling when the expiry action is NOTIFY.
	FlaggedReason KeywordStopReason `bson:"flagged_reason,omitempty"`
	// LastHitAt is the end of the last evaluated crawl that pulled an item into the keyword's topic.
	LastHitAt *time.Time `bson:"last_hit_at,omitempty"`
	// EmptyCrawls counts consecutive evaluated crawls that pulled nothing into the topic.
	EmptyCrawls int `bson:"empty_crawls,omitempty"`
	// ItemsIntoTopic totals items the keyword's crawls pulled into its topic.
	ItemsIntoTopic int64 `bson:"items_into_topic,omitempty"`
	// EvaluatedUntil is the finish time of the last crawl the sweep evaluated.
	EvaluatedUntil *time.Time `bson:"evaluated_until,omitempty"`
}

// LiveSince returns when the keyword's current active period started.
func (k ScraperKeyword) LiveSince() time.Time {
	if k.ActivatedAt != nil {
		return *k.ActivatedAt
	}
	return k.CreatedAt
}

// KeywordReplacement contains the only fields clients may create or replace.
type KeywordReplacement struct {
	Query    string
	IsActive bool
	// ExpiresAt is an optional explicit end of life; nil means none.
	ExpiresAt *time.Time
}

// KeywordSort identifies the allowed keyword list ordering fields.
type KeywordSort string

const (
	// KeywordSortQuery orders keywords by their normalized query.
	KeywordSortQuery KeywordSort = "query"
	// KeywordSortCreatedAt orders keywords by their creation time.
	KeywordSortCreatedAt KeywordSort = "created_at"
	// KeywordSortUpdatedAt orders keywords by their update time.
	KeywordSortUpdatedAt KeywordSort = "updated_at"
)

// KeywordListOptions contains source-local filters, pagination, and sorting.
type KeywordListOptions struct {
	IsActive *bool
	Origin   *KeywordOriginType
	Archived *bool
	// TopicID keeps only TOPIC keywords proposed from this topic.
	TopicID    *string
	PageNumber int64
	PageSize   int64
	Sort       KeywordSort
	Descending bool
}

// KeywordPage contains one page and the matching total before pagination.
type KeywordPage struct {
	Items      []ScraperKeyword
	TotalItems int64
}

// ValidateKeywordSource rejects unknown sources and News keyword operations.
func ValidateKeywordSource(source Source) error {
	if !source.IsValid() {
		return ErrScraperNotFound
	}
	if source == SourceNews {
		return ErrSourceCapabilityUnsupported
	}
	return nil
}

// ValidateKeywordListOptions checks supported filters, paging, and skip overflow.
func ValidateKeywordListOptions(options KeywordListOptions) error {
	if options.PageNumber < 1 {
		return NewValidationError("page[number]", "must be greater than zero")
	}
	if options.PageSize < 1 || options.PageSize > 100 {
		return NewValidationError("page[size]", "must be between 1 and 100")
	}
	if options.PageNumber-1 > math.MaxInt64/options.PageSize {
		return NewValidationError("page[number]", "is too large")
	}
	if options.Origin != nil && *options.Origin != KeywordOriginUser && *options.Origin != KeywordOriginTopic {
		return NewValidationError("filter[origin]", "must be USER or TOPIC")
	}
	switch options.Sort {
	case KeywordSortQuery, KeywordSortCreatedAt, KeywordSortUpdatedAt:
		return nil
	default:
		return NewValidationError("sort", "must be query, created_at, or updated_at")
	}
}
