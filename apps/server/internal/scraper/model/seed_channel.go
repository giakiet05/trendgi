package model

import (
	"math"
	"time"
)

// SeedChannel is one source-owned target selected for direct crawling.
type SeedChannel struct {
	ID            string             `bson:"_id"`
	Source        Source             `bson:"source"`
	TargetKey     string             `bson:"target_key"`
	DisplayName   string             `bson:"display_name"`
	URL           string             `bson:"url,omitempty"`
	IsActive      bool               `bson:"is_active"`
	ChannelConfig *SeedChannelConfig `bson:"channel_config"`
	CreatedAt     time.Time          `bson:"created_at"`
	UpdatedAt     time.Time          `bson:"updated_at"`
	// Crawl is joined from the crawl queue on reads; nil for News and for seeds the queue has not seen.
	Crawl *CrawlState `bson:"-"`
}

// SeedChannelConfig holds the source-specific YouTube or News settings.
// Service validation allows only the fields belonging to the source.
type SeedChannelConfig struct {
	Group            *string  `bson:"group,omitempty"`
	PublisherID      string   `bson:"publisher_id,omitempty"`
	RSSIndexURL      *string  `bson:"rss_index_url,omitempty"`
	FeedURLs         []string `bson:"feed_urls,omitempty"`
	DefaultTimezone  *string  `bson:"default_timezone,omitempty"`
	FeedPathPrefixes []string `bson:"feed_path_prefixes,omitempty"`
}

// SeedChannelReplacement contains the mutable fields shared by POST and PUT.
type SeedChannelReplacement struct {
	TargetKey     string
	DisplayName   string
	URL           string
	IsActive      bool
	ChannelConfig *SeedChannelConfig
}

// SeedChannelSort identifies an allowed field for listing seed channels.
type SeedChannelSort string

const (
	// SeedChannelSortDisplayName orders seeds by their display name.
	SeedChannelSortDisplayName SeedChannelSort = "display_name"
	// SeedChannelSortCreatedAt orders seeds by their creation time.
	SeedChannelSortCreatedAt SeedChannelSort = "created_at"
	// SeedChannelSortUpdatedAt orders seeds by their last update time.
	SeedChannelSortUpdatedAt SeedChannelSort = "updated_at"
)

// SeedCrawlFilter selects seeds by what their crawls returned.
type SeedCrawlFilter string

const (
	// SeedCrawlFailing selects seeds whose latest crawl failed.
	SeedCrawlFailing SeedCrawlFilter = "FAILING"
	// SeedCrawlSilent selects seeds that were crawled successfully but never showed a post.
	SeedCrawlSilent SeedCrawlFilter = "SILENT"
	// SeedCrawlDormant selects seeds without a post for two weeks.
	SeedCrawlDormant SeedCrawlFilter = "DORMANT"
)

// SeedChannelListOptions contains validated pagination, sorting, and filtering.
type SeedChannelListOptions struct {
	IsActive   *bool
	Crawl      SeedCrawlFilter
	PageNumber int64
	PageSize   int64
	Sort       SeedChannelSort
	Descending bool
}

// SeedChannelPage is a page of seeds with the matching total before pagination.
type SeedChannelPage struct {
	Items      []SeedChannel
	TotalItems int64
}

// ValidateSeedChannelListOptions checks API paging/sort rules and skip overflow.
func ValidateSeedChannelListOptions(options SeedChannelListOptions) error {
	if options.PageNumber < 1 {
		return NewValidationError("page[number]", "must be greater than zero")
	}
	if options.PageSize < 1 || options.PageSize > 100 {
		return NewValidationError("page[size]", "must be between 1 and 100")
	}
	if options.PageNumber-1 > math.MaxInt64/options.PageSize {
		return NewValidationError("page[number]", "is too large")
	}
	switch options.Crawl {
	case "", SeedCrawlFailing, SeedCrawlSilent, SeedCrawlDormant:
	default:
		return NewValidationError("filter[crawl]", "must be FAILING, SILENT, or DORMANT")
	}
	switch options.Sort {
	case SeedChannelSortDisplayName, SeedChannelSortCreatedAt, SeedChannelSortUpdatedAt:
		return nil
	default:
		return NewValidationError("sort", "must be display_name, created_at, or updated_at")
	}
}
