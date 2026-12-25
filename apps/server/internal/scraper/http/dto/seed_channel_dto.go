package dto

import (
	"bytes"
	"encoding/json"
	"net/url"
	"strconv"
	"strings"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// SeedChannelRequest is the full body used by seed creation and replacement.
type SeedChannelRequest struct {
	TargetKey     *string         `json:"target_key"`
	DisplayName   *string         `json:"display_name"`
	URL           *string         `json:"url,omitempty"`
	IsActive      *bool           `json:"is_active"`
	ChannelConfig json.RawMessage `json:"channel_config"`
}

// youTubeChannelPayload is the closed YouTube request/response config object.
type youTubeChannelPayload struct {
	Group *string `json:"group,omitempty"`
}

// newsChannelPayload is the closed News request/response config object.
type newsChannelPayload struct {
	PublisherID      string   `json:"publisher_id"`
	RSSIndexURL      *string  `json:"rss_index_url,omitempty"`
	FeedURLs         []string `json:"feed_urls,omitempty"`
	DefaultTimezone  *string  `json:"default_timezone,omitempty"`
	FeedPathPrefixes []string `json:"feed_path_prefixes,omitempty"`
}

// SeedChannelResponse represents a source-specific seed without exposing BSON.
type SeedChannelResponse struct {
	ID            string       `json:"id"`
	Source        model.Source `json:"source"`
	TargetKey     string       `json:"target_key"`
	DisplayName   string       `json:"display_name"`
	URL           string       `json:"url,omitempty"`
	IsActive      bool         `json:"is_active"`
	ChannelConfig any          `json:"channel_config"`
	CreatedAt     string       `json:"created_at"`
	UpdatedAt     string       `json:"updated_at"`
	// Crawl is null for News, for seeds never queued, and in create and update responses.
	Crawl *seedCrawlResponse `json:"crawl"`
}

// seedCrawlResponse is what the crawl queue remembers about one seed.
type seedCrawlResponse struct {
	LastAttemptAt     *string  `json:"last_attempt_at"`
	LastSuccessAt     *string  `json:"last_success_at"`
	NextDueAt         string   `json:"next_due_at"`
	IntervalHours     int      `json:"interval_hours"`
	PostsPerDay       *float64 `json:"posts_per_day"`
	LatestPublishedAt *string  `json:"latest_published_at"`
	Failures          int      `json:"consecutive_failures"`
	LastError         *string  `json:"last_error"`
	Dormant           bool     `json:"dormant"`
}

// newSeedCrawlResponse maps a crawl state to JSON; a missing state stays null.
func newSeedCrawlResponse(state *model.CrawlState) *seedCrawlResponse {
	if state == nil {
		return nil
	}
	response := &seedCrawlResponse{LastAttemptAt: optionalRunTime(state.LastAttemptAt), LastSuccessAt: optionalRunTime(state.LastSuccessAt),
		NextDueAt: formatAPITime(state.NextDueAt), IntervalHours: state.IntervalHours, PostsPerDay: state.PostsPerDay,
		LatestPublishedAt: optionalRunTime(state.LatestPublishedAt), Failures: state.ConsecutiveFailures, Dormant: state.Dormant}
	if state.LastError != "" {
		response.LastError = &state.LastError
	}
	return response
}

// DecodeReplacement enforces required transport fields, preserving false/null.
func (r SeedChannelRequest) DecodeReplacement(source model.Source) (model.SeedChannelReplacement, error) {
	if r.TargetKey == nil {
		return model.SeedChannelReplacement{}, newRequestValidationError("target_key", "is required")
	}
	if r.DisplayName == nil {
		return model.SeedChannelReplacement{}, newRequestValidationError("display_name", "is required")
	}
	if r.IsActive == nil {
		return model.SeedChannelReplacement{}, newRequestValidationError("is_active", "is required")
	}
	if len(r.ChannelConfig) == 0 {
		return model.SeedChannelReplacement{}, newRequestValidationError("channel_config", "is required")
	}
	config, err := decodeSeedChannelConfig(source, r.ChannelConfig)
	if err != nil {
		return model.SeedChannelReplacement{}, err
	}
	var rawURL string
	if r.URL != nil {
		rawURL = *r.URL
	}
	return model.SeedChannelReplacement{
		TargetKey: *r.TargetKey, DisplayName: *r.DisplayName,
		URL: rawURL, IsActive: *r.IsActive, ChannelConfig: config,
	}, nil
}

// decodeSeedChannelConfig decodes only the fields supported by the source.
func decodeSeedChannelConfig(source model.Source, raw json.RawMessage) (*model.SeedChannelConfig, error) {
	if bytes.Equal(bytes.TrimSpace(raw), []byte("null")) {
		return nil, nil
	}
	switch source {
	case model.SourceThreads, model.SourceTikTok, model.SourceFacebook:
		return nil, newRequestValidationError("channel_config", "must be null for this source")
	case model.SourceYouTube:
		var payload youTubeChannelPayload
		if err := decodeSeedConfigObject(raw, &payload); err != nil {
			return nil, err
		}
		return &model.SeedChannelConfig{Group: payload.Group}, nil
	case model.SourceNews:
		var payload newsChannelPayload
		if err := decodeSeedConfigObject(raw, &payload); err != nil {
			return nil, err
		}
		return &model.SeedChannelConfig{
			PublisherID: payload.PublisherID, RSSIndexURL: payload.RSSIndexURL,
			FeedURLs: payload.FeedURLs, DefaultTimezone: payload.DefaultTimezone,
			FeedPathPrefixes: payload.FeedPathPrefixes,
		}, nil
	default:
		return nil, model.ErrScraperNotFound
	}
}

// decodeSeedConfigObject prefixes nested JSON errors with channel_config.
func decodeSeedConfigObject(raw json.RawMessage, destination any) error {
	if err := httpserver.DecodeJSONObject(raw, destination); err != nil {
		if err == httpserver.ErrMalformedJSON {
			return &httpserver.JSONTypeError{Field: "channel_config"}
		}
		return prefixJSONFieldError(err, "channel_config")
	}
	return nil
}

// NewSeedChannelResponse maps the domain model into its public JSON shape.
func NewSeedChannelResponse(seed model.SeedChannel) SeedChannelResponse {
	var config any
	if seed.ChannelConfig != nil {
		switch seed.Source {
		case model.SourceYouTube:
			config = youTubeChannelPayload{Group: seed.ChannelConfig.Group}
		case model.SourceNews:
			config = newsChannelPayload{
				PublisherID: seed.ChannelConfig.PublisherID, RSSIndexURL: seed.ChannelConfig.RSSIndexURL,
				FeedURLs: seed.ChannelConfig.FeedURLs, DefaultTimezone: seed.ChannelConfig.DefaultTimezone,
				FeedPathPrefixes: seed.ChannelConfig.FeedPathPrefixes,
			}
		}
	}
	return SeedChannelResponse{
		ID: seed.ID, Source: seed.Source, TargetKey: seed.TargetKey,
		DisplayName: seed.DisplayName, URL: seed.URL, IsActive: seed.IsActive, ChannelConfig: config,
		CreatedAt: formatAPITime(seed.CreatedAt), UpdatedAt: formatAPITime(seed.UpdatedAt),
		Crawl: newSeedCrawlResponse(seed.Crawl),
	}
}

// ParseSeedChannelQuery strictly parses the seed list query without silent defaults.
func ParseSeedChannelQuery(rawQuery string) (model.SeedChannelListOptions, error) {
	options := model.SeedChannelListOptions{
		PageNumber: 1, PageSize: 20, Sort: model.SeedChannelSortDisplayName,
	}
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
		case "filter[crawl]":
			options.Crawl = model.SeedCrawlFilter(value)
			if value == "" {
				return options, newRequestValidationError(key, "must be FAILING, SILENT, or DORMANT")
			}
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
			options.Sort = model.SeedChannelSort(strings.TrimPrefix(value, "-"))
		default:
			return options, newRequestValidationError(key, "is not allowed")
		}
	}
	if err := model.ValidateSeedChannelListOptions(options); err != nil {
		return options, err
	}
	return options, nil
}
