package service

import (
	"context"
	"errors"
	"fmt"
	"net/url"
	"regexp"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/google/uuid"
)

var (
	seedHandlePattern = regexp.MustCompile(`^[a-z0-9._]+$`)
	// facebookTargetPattern matches a Page vanity name or numeric Page ID (letters, digits, dots), or a
	// public Group as `groups/<numeric ID or vanity>` (Group vanities may also hold underscores and hyphens).
	facebookTargetPattern = regexp.MustCompile(`^(?:[a-z0-9.]{2,100}|groups/[a-z0-9._-]{2,100})$`)
	youTubeIDPattern      = regexp.MustCompile(`^UC[A-Za-z0-9_-]{22}$`)
)

// SeedChannelRepository persists source-owned seeds independently of the service.
// Methods preserve context failures and return model.ErrDatabaseUnavailable on outages.
type SeedChannelRepository interface {
	// List returns a stable page restricted to source and the supplied filters.
	List(ctx context.Context, source model.Source, options model.SeedChannelListOptions) (model.SeedChannelPage, error)
	// Create persists seed; an existing source/target pair returns model.ErrDuplicateSeedChannel.
	Create(ctx context.Context, seed model.SeedChannel) (model.SeedChannel, error)
	// Replace updates mutable fields by source and ID while preserving identity
	// and created_at. Missing seeds return model.ErrSeedChannelNotFound; duplicate
	// source/target pairs return model.ErrDuplicateSeedChannel.
	Replace(ctx context.Context, source model.Source, id string, replacement model.SeedChannelReplacement) (model.SeedChannel, error)
	// Delete permanently removes a seed of source; a missing seed returns model.ErrSeedChannelNotFound.
	Delete(ctx context.Context, source model.Source, id string) error
}

// SeedChannelService validates source-specific seeds and delegates persistence.
type SeedChannelService struct {
	repository SeedChannelRepository
	now        func() time.Time
}

// NewSeedChannelService creates a seed service; nil repositories return an error.
func NewSeedChannelService(repository SeedChannelRepository) (*SeedChannelService, error) {
	if repository == nil {
		return nil, errors.New("seed channel repository is required")
	}
	return &SeedChannelService{repository: repository, now: time.Now}, nil
}

// ListSeedChannels validates source and options and returns matching seed metadata.
func (s *SeedChannelService) ListSeedChannels(ctx context.Context, source model.Source, options model.SeedChannelListOptions) (model.SeedChannelPage, error) {
	if !source.IsValid() {
		return model.SeedChannelPage{}, model.ErrScraperNotFound
	}
	if err := model.ValidateSeedChannelListOptions(options); err != nil {
		return model.SeedChannelPage{}, err
	}
	page, err := s.repository.List(ctx, source, options)
	if err != nil {
		return model.SeedChannelPage{}, fmt.Errorf("list seed channels for scraper %q: %w", source, err)
	}
	return page, nil
}

// CreateSeedChannel normalizes input, assigns identity/time, and stores a seed.
func (s *SeedChannelService) CreateSeedChannel(ctx context.Context, source model.Source, replacement model.SeedChannelReplacement) (model.SeedChannel, error) {
	if !source.IsValid() {
		return model.SeedChannel{}, model.ErrScraperNotFound
	}
	normalized, err := normalizeSeedChannel(source, replacement)
	if err != nil {
		return model.SeedChannel{}, err
	}
	// BSON dates store milliseconds; the POST response must match later reads.
	now := s.now().UTC().Truncate(time.Millisecond)
	id, err := uuid.NewV7()
	if err != nil {
		return model.SeedChannel{}, fmt.Errorf("create seed channel ID: %w", err)
	}
	seed, err := s.repository.Create(ctx, model.SeedChannel{
		ID: id.String(), Source: source, TargetKey: normalized.TargetKey,
		DisplayName: normalized.DisplayName, URL: normalized.URL, IsActive: normalized.IsActive,
		ChannelConfig: normalized.ChannelConfig, CreatedAt: now, UpdatedAt: now,
	})
	if err != nil {
		return model.SeedChannel{}, fmt.Errorf("create seed channel for scraper %q: %w", source, err)
	}
	return seed, nil
}

// ReplaceSeedChannel replaces a canonical seed ID only under its owning source.
func (s *SeedChannelService) ReplaceSeedChannel(ctx context.Context, source model.Source, id string, replacement model.SeedChannelReplacement) (model.SeedChannel, error) {
	if !source.IsValid() {
		return model.SeedChannel{}, model.ErrScraperNotFound
	}
	if err := validateSeedChannelID(id); err != nil {
		return model.SeedChannel{}, err
	}
	normalized, err := normalizeSeedChannel(source, replacement)
	if err != nil {
		return model.SeedChannel{}, err
	}
	seed, err := s.repository.Replace(ctx, source, id, normalized)
	if err != nil {
		return model.SeedChannel{}, fmt.Errorf("replace seed channel %q: %w", id, err)
	}
	return seed, nil
}

// DeleteSeedChannel permanently removes a seed so later runs no longer collect it.
//
// Items already collected from the channel stay. Returns ErrSeedChannelNotFound for a missing seed.
func (s *SeedChannelService) DeleteSeedChannel(ctx context.Context, source model.Source, id string) error {
	if !source.IsValid() {
		return model.ErrScraperNotFound
	}
	if err := validateSeedChannelID(id); err != nil {
		return err
	}
	if err := s.repository.Delete(ctx, source, id); err != nil {
		return fmt.Errorf("delete seed channel %q: %w", id, err)
	}
	return nil
}

// validateSeedChannelID enforces canonical lowercase UUIDv7 syntax, returning ErrInvalidSeedChannelID otherwise.
func validateSeedChannelID(id string) error {
	parsedID, err := uuid.Parse(id)
	if err != nil || parsedID.Version() != 7 || parsedID.Variant() != uuid.RFC4122 || parsedID.String() != id {
		return model.ErrInvalidSeedChannelID
	}
	return nil
}

// normalizeSeedChannel returns an independent, validated copy of mutable input.
func normalizeSeedChannel(source model.Source, input model.SeedChannelReplacement) (model.SeedChannelReplacement, error) {
	input.TargetKey = strings.TrimSpace(input.TargetKey)
	input.DisplayName = strings.TrimSpace(input.DisplayName)
	input.URL = strings.TrimSpace(input.URL)
	if input.DisplayName == "" {
		return input, model.NewValidationError("display_name", "must not be empty")
	}
	if input.TargetKey == "" {
		return input, model.NewValidationError("target_key", "must not be empty")
	}
	if input.URL != "" && !isHTTPOrHTTPSSeedURL(input.URL) {
		return input, model.NewValidationError("url", "must be an absolute HTTP or HTTPS URL without credentials")
	}
	switch source {
	case model.SourceThreads, model.SourceTikTok:
		input.TargetKey = strings.ToLower(strings.TrimPrefix(input.TargetKey, "@"))
		if !seedHandlePattern.MatchString(input.TargetKey) {
			return input, model.NewValidationError("target_key", "must be a profile handle containing letters, digits, dots, or underscores")
		}
		if input.ChannelConfig != nil {
			return input, model.NewValidationError("channel_config", "must be null for this source")
		}
	case model.SourceFacebook:
		input.TargetKey = strings.ToLower(strings.TrimPrefix(input.TargetKey, "@"))
		if !facebookTargetPattern.MatchString(input.TargetKey) {
			return input, model.NewValidationError("target_key", "must be a Facebook Page name (letters, digits, dots) or groups/<group ID>")
		}
		if input.ChannelConfig != nil {
			return input, model.NewValidationError("channel_config", "must be null for this source")
		}
	case model.SourceYouTube:
		if !youTubeIDPattern.MatchString(input.TargetKey) {
			return input, model.NewValidationError("target_key", "must be a UC channel ID with 24 characters")
		}
		if input.ChannelConfig != nil {
			config := *input.ChannelConfig
			if config.PublisherID != "" || config.RSSIndexURL != nil || config.FeedURLs != nil || config.DefaultTimezone != nil || config.FeedPathPrefixes != nil {
				return input, model.NewValidationError("channel_config", "only group is allowed for YouTube")
			}
			if config.Group != nil {
				group := strings.TrimSpace(*config.Group)
				config.Group = &group
			}
			input.ChannelConfig = &config
		}
	case model.SourceNews:
		input.TargetKey = strings.ToLower(input.TargetKey)
		config, err := normalizeNewsConfig(input.ChannelConfig)
		if err != nil {
			return input, err
		}
		input.ChannelConfig = config
	default:
		return input, model.ErrScraperNotFound
	}
	return input, nil
}

// normalizeNewsConfig validates News identity, RSS entry points, and optional filters.
func normalizeNewsConfig(input *model.SeedChannelConfig) (*model.SeedChannelConfig, error) {
	if input == nil {
		return nil, model.NewValidationError("channel_config", "is required for News")
	}
	config := *input
	if config.Group != nil {
		return nil, model.NewValidationError("channel_config.group", "is not allowed for News")
	}
	config.PublisherID = strings.TrimSpace(config.PublisherID)
	if config.PublisherID == "" {
		return nil, model.NewValidationError("channel_config.publisher_id", "must not be empty")
	}
	if config.RSSIndexURL != nil {
		value := strings.TrimSpace(*config.RSSIndexURL)
		if !isHTTPSSeedURL(value) {
			return nil, model.NewValidationError("channel_config.rss_index_url", "must be an absolute HTTPS URL without credentials")
		}
		config.RSSIndexURL = &value
	}
	config.FeedURLs = append([]string(nil), input.FeedURLs...)
	seen := make(map[string]bool)
	for index, value := range config.FeedURLs {
		value = strings.TrimSpace(value)
		field := fmt.Sprintf("channel_config.feed_urls[%d]", index)
		if !isHTTPSSeedURL(value) || seen[value] {
			return nil, model.NewValidationError(field, "must be a unique absolute HTTPS URL without credentials")
		}
		seen[value] = true
		config.FeedURLs[index] = value
	}
	if config.RSSIndexURL == nil && len(config.FeedURLs) == 0 {
		return nil, model.NewValidationError("channel_config", "requires rss_index_url or at least one feed URL")
	}
	if config.DefaultTimezone != nil {
		value := strings.TrimSpace(*config.DefaultTimezone)
		if value == "" || value == "Local" {
			return nil, model.NewValidationError("channel_config.default_timezone", "must be a valid IANA timezone")
		}
		if _, err := time.LoadLocation(value); err != nil {
			return nil, model.NewValidationError("channel_config.default_timezone", "must be a valid IANA timezone")
		}
		config.DefaultTimezone = &value
	}
	config.FeedPathPrefixes = append([]string(nil), input.FeedPathPrefixes...)
	seen = make(map[string]bool)
	for index, value := range config.FeedPathPrefixes {
		value = strings.TrimSpace(value)
		if !strings.HasPrefix(value, "/") || seen[value] {
			return nil, model.NewValidationError(fmt.Sprintf("channel_config.feed_path_prefixes[%d]", index), "must be unique and begin with /")
		}
		seen[value] = true
		config.FeedPathPrefixes[index] = value
	}
	return &config, nil
}

// isHTTPSSeedURL checks RSS URL syntax without fetching the resource.
func isHTTPSSeedURL(value string) bool {
	parsed, err := url.Parse(value)
	return err == nil && parsed.Scheme == "https" && parsed.Hostname() != "" && parsed.User == nil && parsed.Opaque == ""
}

// isHTTPOrHTTPSSeedURL checks optional profile/channel link URL syntax without fetching the resource.
func isHTTPOrHTTPSSeedURL(value string) bool {
	parsed, err := url.Parse(value)
	return err == nil && (parsed.Scheme == "https" || parsed.Scheme == "http") && parsed.Hostname() != "" && parsed.User == nil && parsed.Opaque == ""
}
