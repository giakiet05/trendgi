package dto

import (
	"net/url"
	"strconv"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// KeywordRequest is the closed mutable payload used by POST and PUT.
type KeywordRequest struct {
	Query    *string `json:"query"`
	IsActive *bool   `json:"is_active"`
	// ExpiresAt is an optional RFC 3339 end of life; omitted or null means none.
	ExpiresAt *string `json:"expires_at"`
}

// DeletedResponse confirms a permanent deletion of the target with ID.
type DeletedResponse struct {
	ID      string `json:"id"`
	Deleted bool   `json:"deleted"`
}

// KeywordOriginResponse exposes provenance with an explicit null user Topic ID.
type KeywordOriginResponse struct {
	Type    model.KeywordOriginType `json:"type"`
	TopicID *string                 `json:"topic_id"`
	// TopicName is the topic's name at approval, or its current name for older keywords; null when unknown.
	TopicName *string `json:"topic_name"`
}

// KeywordResponse maps a stored keyword to public JSON without BSON fields.
type KeywordResponse struct {
	ID        string                `json:"id"`
	Source    model.Source          `json:"source"`
	Query     string                `json:"query"`
	Origin    KeywordOriginResponse `json:"origin"`
	IsActive  bool                  `json:"is_active"`
	CreatedAt string                `json:"created_at"`
	UpdatedAt string                `json:"updated_at"`
	// Lifecycle fields written by the expiry sweep; null when unset.
	ActivatedAt    *string `json:"activated_at"`
	ExpiresAt      *string `json:"expires_at"`
	ArchivedAt     *string `json:"archived_at"`
	DisabledAt     *string `json:"disabled_at"`
	DisabledReason *string `json:"disabled_reason"`
	FlaggedReason  *string `json:"flagged_reason"`
	LastHitAt      *string `json:"last_hit_at"`
	EmptyCrawls    int     `json:"empty_crawls"`
	ItemsIntoTopic int64   `json:"items_into_topic"`
}

// DecodeReplacement requires both fields while accepting an explicit false value.
func (r KeywordRequest) DecodeReplacement() (model.KeywordReplacement, error) {
	if r.Query == nil {
		return model.KeywordReplacement{}, newRequestValidationError("query", "is required")
	}
	if r.IsActive == nil {
		return model.KeywordReplacement{}, newRequestValidationError("is_active", "is required")
	}
	replacement := model.KeywordReplacement{Query: *r.Query, IsActive: *r.IsActive}
	if r.ExpiresAt != nil {
		expires, err := time.Parse(time.RFC3339Nano, *r.ExpiresAt)
		if err != nil {
			return model.KeywordReplacement{}, newRequestValidationError("expires_at", "must be an RFC 3339 timestamp")
		}
		replacement.ExpiresAt = &expires
	}
	return replacement, nil
}

// optionalTime formats a nullable timestamp for the API.
func optionalTime(value *time.Time) *string {
	if value == nil {
		return nil
	}
	formatted := formatAPITime(*value)
	return &formatted
}

// optionalReason returns nil for an empty stop reason.
func optionalReason(value model.KeywordStopReason) *string {
	if value == "" {
		return nil
	}
	reason := string(value)
	return &reason
}

// NewKeywordResponse converts identity, provenance, and timestamps to API values.
func NewKeywordResponse(keyword model.ScraperKeyword) KeywordResponse {
	return KeywordResponse{
		ID: keyword.ID, Source: keyword.Source, Query: keyword.Query, IsActive: keyword.IsActive,
		Origin:    KeywordOriginResponse{Type: keyword.Origin.Type, TopicID: keyword.Origin.TopicID, TopicName: keyword.Origin.TopicName},
		CreatedAt: formatAPITime(keyword.CreatedAt), UpdatedAt: formatAPITime(keyword.UpdatedAt),
		ActivatedAt: optionalTime(keyword.ActivatedAt), ExpiresAt: optionalTime(keyword.ExpiresAt),
		ArchivedAt: optionalTime(keyword.ArchivedAt),
		DisabledAt: optionalTime(keyword.DisabledAt), DisabledReason: optionalReason(keyword.DisabledReason),
		FlaggedReason: optionalReason(keyword.FlaggedReason), LastHitAt: optionalTime(keyword.LastHitAt),
		EmptyCrawls: keyword.EmptyCrawls, ItemsIntoTopic: keyword.ItemsIntoTopic,
	}
}

// ParseKeywordQuery rejects unknown, repeated, or invalid list parameters.
func ParseKeywordQuery(rawQuery string) (model.KeywordListOptions, error) {
	options := model.KeywordListOptions{PageNumber: 1, PageSize: 20, Sort: model.KeywordSortQuery}
	values, err := url.ParseQuery(rawQuery)
	if err != nil {
		return options, newRequestValidationError("query", "must use valid query encoding")
	}
	for key, entries := range values {
		if len(entries) != 1 {
			return options, newRequestValidationError(key, "must appear only once")
		}
		value := entries[0]
		switch key {
		case "filter[is_active]":
			if value != "true" && value != "false" {
				return options, newRequestValidationError(key, "must be true or false")
			}
			active := value == "true"
			options.IsActive = &active
		case "filter[origin]":
			origin := model.KeywordOriginType(value)
			options.Origin = &origin
		case "filter[topic_id]":
			topicID := strings.TrimSpace(value)
			if topicID == "" || len(topicID) > 64 {
				return options, newRequestValidationError(key, "must be a topic ID")
			}
			options.TopicID = &topicID
		case "filter[archived]":
			if value != "true" && value != "false" {
				return options, newRequestValidationError(key, "must be true or false")
			}
			archived := value == "true"
			options.Archived = &archived
		case "page[number]", "page[size]":
			number, err := strconv.ParseInt(value, 10, 64)
			if err != nil {
				return options, newRequestValidationError(key, "must be a positive integer")
			}
			if key == "page[number]" {
				options.PageNumber = number
			} else {
				options.PageSize = number
			}
		case "sort":
			options.Descending = strings.HasPrefix(value, "-")
			options.Sort = model.KeywordSort(strings.TrimPrefix(value, "-"))
		default:
			return options, newRequestValidationError(key, "is not allowed")
		}
	}
	if err := model.ValidateKeywordListOptions(options); err != nil {
		return options, err
	}
	return options, nil
}
