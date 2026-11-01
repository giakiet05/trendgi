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
type KeywordOrigin struct {
	Type    KeywordOriginType `bson:"type"`
	TopicID *string           `bson:"topic_id"`
}

// ScraperKeyword is one normalized search query owned by a single source.
type ScraperKeyword struct {
	ID        string        `bson:"_id"`
	Source    Source        `bson:"source"`
	Query     string        `bson:"query"`
	Origin    KeywordOrigin `bson:"origin"`
	IsActive  bool          `bson:"is_active"`
	CreatedAt time.Time     `bson:"created_at"`
	UpdatedAt time.Time     `bson:"updated_at"`
}

// KeywordReplacement contains the only fields clients may create or replace.
type KeywordReplacement struct {
	Query    string
	IsActive bool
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
	IsActive   *bool
	Origin     *KeywordOriginType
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
