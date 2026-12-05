package service

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/google/uuid"
)

// KeywordRepository persists source-owned keywords while preserving provenance.
type KeywordRepository interface {
	// List returns a stable page matching source and the supplied filters.
	List(context.Context, model.Source, model.KeywordListOptions) (model.KeywordPage, error)
	// Create inserts a keyword; a duplicate source/query returns ErrDuplicateKeyword.
	Create(context.Context, model.ScraperKeyword) (model.ScraperKeyword, error)
	// Replace preserves ID, source, origin, and created_at. Missing keywords return
	// ErrKeywordNotFound; duplicate queries return ErrDuplicateKeyword.
	Replace(context.Context, model.Source, string, model.KeywordReplacement) (model.ScraperKeyword, error)
	// Archive moves a keyword to the archive, stopping collection until restored or deleted.
	Archive(context.Context, model.Source, string, time.Time) (model.ScraperKeyword, error)
	// Restore reactivates an archived keyword, resetting its TTL from now.
	Restore(context.Context, model.Source, string, time.Time, *time.Duration) (model.ScraperKeyword, error)
	// DeleteFromSource permanently removes a keyword of source; a missing keyword returns ErrKeywordNotFound.
	DeleteFromSource(context.Context, model.Source, string) error
}

// DefaultTTLReader supplies the configured default USER keyword TTL in hours (nil when none).
type DefaultTTLReader interface {
	UserKeywordDefaultTTLHours(ctx context.Context) (*int, error)
}

// TopicNameResolver reads the current names of live topics for keywords approved without a stored name.
type TopicNameResolver interface {
	// TopicNames returns the display name of each found topic by ID; missing topics are absent.
	TopicNames(ctx context.Context, topicIDs []string) (map[string]string, error)
}

// KeywordService validates supported sources and normalizes search queries.
type KeywordService struct {
	repository KeywordRepository
	topics     TopicNameResolver
	defaultTTL DefaultTTLReader
	now        func() time.Time
}

// NewKeywordService constructs a service; a nil repository returns an error.
func NewKeywordService(repository KeywordRepository) (*KeywordService, error) {
	if repository == nil {
		return nil, errors.New("keyword repository is required")
	}
	return &KeywordService{repository: repository, now: time.Now}, nil
}

// WithTopicNames makes listing fill missing topic names of TOPIC keywords from resolver and returns the service.
// Without it, keywords approved before topic names were stored keep a null name.
func (s *KeywordService) WithTopicNames(resolver TopicNameResolver) *KeywordService {
	s.topics = resolver
	return s
}

// WithDefaultTTL attaches a policy reader so restoring an expired USER keyword can apply the default TTL.
func (s *KeywordService) WithDefaultTTL(reader DefaultTTLReader) *KeywordService {
	s.defaultTTL = reader
	return s
}

// ListKeywords validates source/options and wraps persistence failures unchanged.
func (s *KeywordService) ListKeywords(ctx context.Context, source model.Source, options model.KeywordListOptions) (model.KeywordPage, error) {
	if err := model.ValidateKeywordSource(source); err != nil {
		return model.KeywordPage{}, err
	}
	if err := model.ValidateKeywordListOptions(options); err != nil {
		return model.KeywordPage{}, err
	}
	page, err := s.repository.List(ctx, source, options)
	if err != nil {
		return model.KeywordPage{}, fmt.Errorf("list keywords for scraper %q: %w", source, err)
	}
	if err := s.fillTopicNames(ctx, page.Items); err != nil {
		return model.KeywordPage{}, fmt.Errorf("list keywords for scraper %q: %w", source, err)
	}
	return page, nil
}

// fillTopicNames sets the current topic name on TOPIC keywords stored without one, in place.
// Keywords whose topic no longer exists keep a nil name. A resolver failure is returned.
func (s *KeywordService) fillTopicNames(ctx context.Context, keywords []model.ScraperKeyword) error {
	if s.topics == nil {
		return nil
	}
	var missing []string
	seen := map[string]bool{}
	for _, keyword := range keywords {
		origin := keyword.Origin
		if origin.Type == model.KeywordOriginTopic && origin.TopicID != nil && origin.TopicName == nil && !seen[*origin.TopicID] {
			seen[*origin.TopicID] = true
			missing = append(missing, *origin.TopicID)
		}
	}
	if len(missing) == 0 {
		return nil
	}
	names, err := s.topics.TopicNames(ctx, missing)
	if err != nil {
		return fmt.Errorf("resolve topic names: %w", err)
	}
	for i := range keywords {
		origin := &keywords[i].Origin
		if origin.TopicID == nil || origin.TopicName != nil {
			continue
		}
		if name, ok := names[*origin.TopicID]; ok {
			origin.TopicName = &name
		}
	}
	return nil
}

// CreateKeyword assigns user provenance, a UUIDv7, and UTC millisecond timestamps.
// Invalid inputs fail before persistence; repository errors retain their identity.
func (s *KeywordService) CreateKeyword(ctx context.Context, source model.Source, replacement model.KeywordReplacement) (model.ScraperKeyword, error) {
	if err := model.ValidateKeywordSource(source); err != nil {
		return model.ScraperKeyword{}, err
	}
	normalized, err := normalizeKeyword(replacement)
	if err != nil {
		return model.ScraperKeyword{}, err
	}
	now := s.now().UTC().Truncate(time.Millisecond)
	id, err := uuid.NewV7()
	if err != nil {
		return model.ScraperKeyword{}, fmt.Errorf("create keyword ID: %w", err)
	}
	keyword, err := s.repository.Create(ctx, model.ScraperKeyword{
		ID: id.String(), Source: source, Query: normalized.Query, IsActive: normalized.IsActive,
		Origin: model.KeywordOrigin{Type: model.KeywordOriginUser}, CreatedAt: now, UpdatedAt: now, ExpiresAt: normalized.ExpiresAt,
	})
	if err != nil {
		return model.ScraperKeyword{}, fmt.Errorf("create keyword for scraper %q: %w", source, err)
	}
	return keyword, nil
}

// ReplaceKeyword validates ownership inputs and changes only query and activation.
func (s *KeywordService) ReplaceKeyword(ctx context.Context, source model.Source, id string, replacement model.KeywordReplacement) (model.ScraperKeyword, error) {
	if err := model.ValidateKeywordSource(source); err != nil {
		return model.ScraperKeyword{}, err
	}
	if err := validateKeywordID(id); err != nil {
		return model.ScraperKeyword{}, err
	}
	normalized, err := normalizeKeyword(replacement)
	if err != nil {
		return model.ScraperKeyword{}, err
	}
	keyword, err := s.repository.Replace(ctx, source, id, normalized)
	if err != nil {
		return model.ScraperKeyword{}, fmt.Errorf("replace keyword %q: %w", id, err)
	}
	return keyword, nil
}

// ArchiveKeyword moves a keyword into the archive, stopping collection until restored or deleted.
func (s *KeywordService) ArchiveKeyword(ctx context.Context, source model.Source, id string) (model.ScraperKeyword, error) {
	if err := model.ValidateKeywordSource(source); err != nil {
		return model.ScraperKeyword{}, err
	}
	if err := validateKeywordID(id); err != nil {
		return model.ScraperKeyword{}, err
	}
	keyword, err := s.repository.Archive(ctx, source, id, s.now())
	if err != nil {
		return model.ScraperKeyword{}, fmt.Errorf("archive keyword %q: %w", id, err)
	}
	return keyword, nil
}

// RestoreKeyword activates an archived keyword and resets its TTL from now.
func (s *KeywordService) RestoreKeyword(ctx context.Context, source model.Source, id string) (model.ScraperKeyword, error) {
	if err := model.ValidateKeywordSource(source); err != nil {
		return model.ScraperKeyword{}, err
	}
	if err := validateKeywordID(id); err != nil {
		return model.ScraperKeyword{}, err
	}
	var defaultTTL *time.Duration
	if s.defaultTTL != nil {
		hours, err := s.defaultTTL.UserKeywordDefaultTTLHours(ctx)
		if err != nil {
			return model.ScraperKeyword{}, fmt.Errorf("read default TTL for restore %q: %w", id, err)
		}
		if hours != nil && *hours > 0 {
			d := time.Duration(*hours) * time.Hour
			defaultTTL = &d
		}
	}
	keyword, err := s.repository.Restore(ctx, source, id, s.now(), defaultTTL)
	if err != nil {
		return model.ScraperKeyword{}, fmt.Errorf("restore keyword %q: %w", id, err)
	}
	return keyword, nil
}

// DeleteKeyword permanently removes a keyword so it is no longer searched or listed.
//
// Proposals that linked the keyword keep its ID as history. Returns ErrKeywordNotFound for a missing keyword.
func (s *KeywordService) DeleteKeyword(ctx context.Context, source model.Source, id string) error {
	if err := model.ValidateKeywordSource(source); err != nil {
		return err
	}
	if err := validateKeywordID(id); err != nil {
		return err
	}
	if err := s.repository.DeleteFromSource(ctx, source, id); err != nil {
		return fmt.Errorf("delete keyword %q: %w", id, err)
	}
	return nil
}

// validateKeywordID enforces canonical lowercase UUIDv7 syntax.
func validateKeywordID(id string) error {
	parsedID, err := uuid.Parse(id)
	if err != nil || parsedID.Version() != 7 || parsedID.Variant() != uuid.RFC4122 || parsedID.String() != id {
		return model.ErrInvalidKeywordID
	}
	return nil
}

// normalizeKeyword collapses whitespace and lowercases before checking rune length; an expiry is stored in UTC milliseconds.
func normalizeKeyword(input model.KeywordReplacement) (model.KeywordReplacement, error) {
	if input.ExpiresAt != nil {
		expires := input.ExpiresAt.UTC().Truncate(time.Millisecond)
		input.ExpiresAt = &expires
	}
	input.Query = strings.ToLower(strings.Join(strings.Fields(input.Query), " "))
	length := utf8.RuneCountInString(input.Query)
	if length < 1 || length > 200 {
		return input, model.NewValidationError("query", "must contain 1 to 200 characters after normalization")
	}
	return input, nil
}
