package service

import (
	"context"
	"errors"
	"math"
	"strings"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/google/uuid"
)

// fakeKeywordRepository captures persistence inputs without emulating storage.
type fakeKeywordRepository struct {
	keyword     model.ScraperKeyword
	page        model.KeywordPage
	source      model.Source
	id          string
	options     model.KeywordListOptions
	replacement model.KeywordReplacement
	err         error
	calls       int
}

// List records the filter and returns the configured result or error.
func (r *fakeKeywordRepository) List(_ context.Context, source model.Source, options model.KeywordListOptions) (model.KeywordPage, error) {
	r.calls++
	r.source, r.options = source, options
	return r.page, r.err
}

// Create records the supplied model and returns it as the saved keyword.
func (r *fakeKeywordRepository) Create(_ context.Context, keyword model.ScraperKeyword) (model.ScraperKeyword, error) {
	r.calls++
	r.keyword = keyword
	return keyword, r.err
}

// Replace records source/ID and the mutable replacement without modifying origin.
func (r *fakeKeywordRepository) Replace(_ context.Context, source model.Source, id string, replacement model.KeywordReplacement) (model.ScraperKeyword, error) {
	r.calls++
	r.source, r.id, r.replacement = source, id, replacement
	return r.keyword, r.err
}

// TestKeywordNormalization verifies Unicode length and canonical search queries.
func TestKeywordNormalization(t *testing.T) {
	for _, test := range []struct {
		input, want string
		valid       bool
	}{
		{"  BIGBANG  ", "bigbang", true},
		{"  ĐẾN\tVIỆT\nNAM\u00a0!  ", "đến việt nam !", true},
		{"#BIGBANG + tour", "#bigbang + tour", true},
		{strings.Repeat("Ế", 200), strings.Repeat("ế", 200), true},
		{strings.Repeat("Ế", 201), "", false},
		{" \n\t\u00a0", "", false},
		{"", "", false},
	} {
		t.Run(test.input, func(t *testing.T) {
			repository := &fakeKeywordRepository{}
			service := newKeywordTestService(t, repository)
			fixed := time.Date(2026, 11, 1, 7, 0, 0, 123456789, time.FixedZone("test", 7*3600))
			service.now = func() time.Time { return fixed }
			keyword, err := service.CreateKeyword(context.Background(), model.SourceThreads, model.KeywordReplacement{Query: test.input})
			if !test.valid {
				var validation *model.ValidationError
				if !errors.As(err, &validation) || validation.Field != "query" || repository.calls != 0 {
					t.Fatalf("expected query rejection before persistence, got %v/%d", err, repository.calls)
				}
				return
			}
			if err != nil {
				t.Fatal(err)
			}
			id, parseErr := uuid.Parse(keyword.ID)
			if keyword.Query != test.want || parseErr != nil || id.Version() != 7 || id.Variant() != uuid.RFC4122 || id.String() != keyword.ID || keyword.IsActive || keyword.Source != model.SourceThreads {
				t.Fatalf("unexpected create: %#v %v", keyword, err)
			}
			if keyword.Origin.Type != model.KeywordOriginUser || keyword.Origin.TopicID != nil || !keyword.CreatedAt.Equal(fixed.UTC().Truncate(time.Millisecond)) || keyword.CreatedAt.Location() != time.UTC || !keyword.UpdatedAt.Equal(keyword.CreatedAt) {
				t.Fatalf("unexpected provenance/time: %#v", keyword)
			}
		})
	}
}

// TestKeywordSourceAndIDValidation checks all operations reject unsupported sources.
func TestKeywordSourceAndIDValidation(t *testing.T) {
	if _, err := NewKeywordService(nil); err == nil {
		t.Fatal("accepted missing repository")
	}
	for _, test := range []struct {
		source model.Source
		want   error
	}{
		{model.SourceNews, model.ErrSourceCapabilityUnsupported}, {"unknown", model.ErrScraperNotFound},
	} {
		repository := &fakeKeywordRepository{}
		service := newKeywordTestService(t, repository)
		_, listErr := service.ListKeywords(context.Background(), test.source, model.KeywordListOptions{})
		_, createErr := service.CreateKeyword(context.Background(), test.source, model.KeywordReplacement{})
		_, replaceErr := service.ReplaceKeyword(context.Background(), test.source, "bad", model.KeywordReplacement{})
		for _, err := range []error{listErr, createErr, replaceErr} {
			if !errors.Is(err, test.want) {
				t.Fatalf("expected %v, got %v", test.want, err)
			}
		}
		if repository.calls != 0 {
			t.Fatal("invalid source reached persistence")
		}
	}
	for _, source := range []model.Source{model.SourceThreads, model.SourceTikTok, model.SourceYouTube} {
		repository := &fakeKeywordRepository{}
		service := newKeywordTestService(t, repository)
		if _, err := service.CreateKeyword(context.Background(), source, model.KeywordReplacement{Query: "x"}); err != nil {
			t.Fatal(err)
		}
		_, err := service.ReplaceKeyword(context.Background(), source, "019a0000-0000-4000-8000-000000000001", model.KeywordReplacement{Query: "x"})
		if !errors.Is(err, model.ErrInvalidKeywordID) || repository.calls != 1 {
			t.Fatalf("expected invalid UUIDv7: %v", err)
		}
	}
}

// TestKeywordServiceDelegation verifies normalized updates and wrapped error identity.
func TestKeywordServiceDelegation(t *testing.T) {
	repository := &fakeKeywordRepository{}
	service := newKeywordTestService(t, repository)
	id := "019a0000-0000-7000-8000-000000000001"
	options := model.KeywordListOptions{PageNumber: 1, PageSize: 20, Sort: model.KeywordSortQuery}
	for _, want := range []error{nil, model.ErrDuplicateKeyword, model.ErrKeywordNotFound, model.ErrDatabaseUnavailable, context.Canceled} {
		repository.err = want
		_, err := service.ReplaceKeyword(context.Background(), model.SourceTikTok, id, model.KeywordReplacement{Query: " A  B ", IsActive: true})
		if !errors.Is(err, want) || repository.source != model.SourceTikTok || repository.id != id || repository.replacement.Query != "a b" || !repository.replacement.IsActive {
			t.Fatalf("bad replace delegation: %#v %v", repository, err)
		}
		_, err = service.CreateKeyword(context.Background(), model.SourceThreads, model.KeywordReplacement{Query: "x"})
		if !errors.Is(err, want) {
			t.Fatalf("lost create error: %v", err)
		}
		_, err = service.ListKeywords(context.Background(), model.SourceYouTube, options)
		if !errors.Is(err, want) || repository.source != model.SourceYouTube || repository.options != options {
			t.Fatalf("bad list delegation: %v", err)
		}
	}
	repository.err = nil
	before := repository.calls
	if _, err := service.ReplaceKeyword(context.Background(), model.SourceThreads, id, model.KeywordReplacement{Query: " "}); err == nil || repository.calls != before {
		t.Fatal("invalid replacement reached persistence")
	}
}

// TestKeywordListValidation rejects invalid paging, sorting, and origin values.
func TestKeywordListValidation(t *testing.T) {
	badOrigin := model.KeywordOriginType("unknown")
	for _, options := range []model.KeywordListOptions{
		{PageNumber: 0, PageSize: 20, Sort: model.KeywordSortQuery},
		{PageNumber: 1, PageSize: 0, Sort: model.KeywordSortQuery},
		{PageNumber: 1, PageSize: 101, Sort: model.KeywordSortQuery},
		{PageNumber: math.MaxInt64, PageSize: 20, Sort: model.KeywordSortQuery},
		{PageNumber: 1, PageSize: 20, Sort: "origin"},
		{PageNumber: 1, PageSize: 20, Sort: model.KeywordSortQuery, Origin: &badOrigin},
	} {
		repository := &fakeKeywordRepository{}
		if _, err := newKeywordTestService(t, repository).ListKeywords(context.Background(), model.SourceThreads, options); err == nil || repository.calls != 0 {
			t.Fatalf("invalid list reached storage: %#v", options)
		}
	}
}

// newKeywordTestService constructs the service or fails the caller's test.
func newKeywordTestService(t *testing.T, repository KeywordRepository) *KeywordService {
	t.Helper()
	service, err := NewKeywordService(repository)
	if err != nil {
		t.Fatal(err)
	}
	return service
}
