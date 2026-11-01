package dto

import (
	"net/url"
	"strconv"
	"strings"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// KeywordRequest is the closed mutable payload used by POST and PUT.
type KeywordRequest struct {
	Query    *string `json:"query"`
	IsActive *bool   `json:"is_active"`
}

// KeywordOriginResponse exposes provenance with an explicit null user Topic ID.
type KeywordOriginResponse struct {
	Type    model.KeywordOriginType `json:"type"`
	TopicID *string                 `json:"topic_id"`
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
}

// DecodeReplacement requires both fields while accepting an explicit false value.
func (r KeywordRequest) DecodeReplacement() (model.KeywordReplacement, error) {
	if r.Query == nil {
		return model.KeywordReplacement{}, newRequestValidationError("query", "is required")
	}
	if r.IsActive == nil {
		return model.KeywordReplacement{}, newRequestValidationError("is_active", "is required")
	}
	return model.KeywordReplacement{Query: *r.Query, IsActive: *r.IsActive}, nil
}

// NewKeywordResponse converts identity, provenance, and timestamps to API values.
func NewKeywordResponse(keyword model.ScraperKeyword) KeywordResponse {
	return KeywordResponse{
		ID: keyword.ID, Source: keyword.Source, Query: keyword.Query, IsActive: keyword.IsActive,
		Origin:    KeywordOriginResponse{Type: keyword.Origin.Type, TopicID: keyword.Origin.TopicID},
		CreatedAt: formatAPITime(keyword.CreatedAt), UpdatedAt: formatAPITime(keyword.UpdatedAt),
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
