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
}

// KeywordService validates supported sources and normalizes search queries.
type KeywordService struct {
	repository KeywordRepository
	now        func() time.Time
}

// NewKeywordService constructs a service; a nil repository returns an error.
func NewKeywordService(repository KeywordRepository) (*KeywordService, error) {
	if repository == nil {
		return nil, errors.New("keyword repository is required")
	}
	return &KeywordService{repository: repository, now: time.Now}, nil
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
	return page, nil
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
	parsedID, err := uuid.Parse(id)
	if err != nil || parsedID.Version() != 7 || parsedID.Variant() != uuid.RFC4122 || parsedID.String() != id {
		return model.ScraperKeyword{}, model.ErrInvalidKeywordID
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
