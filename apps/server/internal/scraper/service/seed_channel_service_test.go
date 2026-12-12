package service

import (
	"context"
	"errors"
	"math"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/google/uuid"
)

// fakeSeedRepository records persistence inputs without implementing business rules.
type fakeSeedRepository struct {
	seed        model.SeedChannel
	page        model.SeedChannelPage
	err         error
	calls       int
	source      model.Source
	id          string
	query       model.SeedChannelListOptions
	replacement model.SeedChannelReplacement
}

// List records the query and returns the configured page/error.
func (r *fakeSeedRepository) List(_ context.Context, source model.Source, query model.SeedChannelListOptions) (model.SeedChannelPage, error) {
	r.calls++
	r.source, r.query = source, query
	return r.page, r.err
}

// Create captures the service-generated identity and normalized seed.
func (r *fakeSeedRepository) Create(_ context.Context, seed model.SeedChannel) (model.SeedChannel, error) {
	r.calls++
	r.seed = seed
	return seed, r.err
}

// Replace records ownership and normalized mutable fields.
func (r *fakeSeedRepository) Replace(_ context.Context, source model.Source, id string, replacement model.SeedChannelReplacement) (model.SeedChannel, error) {
	r.calls++
	r.source, r.id, r.replacement = source, id, replacement
	return r.seed, r.err
}

// TestSeedChannelCreateNormalizesSourceTargets verifies all four source formats.
func TestSeedChannelCreateNormalizesSourceTargets(t *testing.T) {
	tests := []struct {
		source model.Source
		target string
		config *model.SeedChannelConfig
		want   string
	}{
		{model.SourceThreads, " @TheAnh28 ", nil, "theanh28"},
		{model.SourceTikTok, " @Creator.Name_1 ", nil, "creator.name_1"},
		{model.SourceYouTube, " UCabsTV34JwALXKGMqHpvUiA ", &model.SeedChannelConfig{Group: seedPointer(" news ")}, "UCabsTV34JwALXKGMqHpvUiA"},
		{model.SourceNews, " VnExpress ", &model.SeedChannelConfig{PublisherID: " vnexpress.net ", RSSIndexURL: seedPointer(" https://vnexpress.net/rss ")}, "vnexpress"},
		{model.SourceFacebook, " @Kenh14.VN ", nil, "kenh14.vn"},
		{model.SourceFacebook, "Groups/Hong_Bien-HN", nil, "groups/hong_bien-hn"},
		{model.SourceFacebook, "groups/1234567890", nil, "groups/1234567890"},
	}
	for _, test := range tests {
		t.Run(string(test.source), func(t *testing.T) {
			repository := &fakeSeedRepository{}
			service := newSeedTestService(t, repository)
			now := time.Date(2026, 11, 1, 10, 0, 0, 123456789, time.FixedZone("ICT", 7*3600))
			service.now = func() time.Time { return now }
			seed, err := service.CreateSeedChannel(context.Background(), test.source, model.SeedChannelReplacement{
				TargetKey: test.target, DisplayName: " Channel name ", IsActive: false, ChannelConfig: test.config,
			})
			if err != nil {
				t.Fatalf("create seed: %v", err)
			}
			if seed.TargetKey != test.want || seed.DisplayName != "Channel name" || seed.IsActive || seed.Source != test.source {
				t.Fatalf("unexpected normalized seed: %#v", seed)
			}
			id, parseErr := uuid.Parse(seed.ID)
			if parseErr != nil || id.Version() != 7 || id.Variant() != uuid.RFC4122 || id.String() != seed.ID || !seed.CreatedAt.Equal(now.Truncate(time.Millisecond)) || seed.CreatedAt.Location() != time.UTC || !seed.UpdatedAt.Equal(seed.CreatedAt) {
				t.Fatalf("unexpected seed identity/timestamps: %#v", seed)
			}
			if test.source == model.SourceYouTube && *seed.ChannelConfig.Group != "news" {
				t.Fatal("group was not trimmed")
			}
		})
	}
}

// TestSeedChannelRejectsInvalidInput verifies domain rejection before persistence.
func TestSeedChannelRejectsInvalidInput(t *testing.T) {
	tests := []struct {
		name   string
		source model.Source
		target string
		config *model.SeedChannelConfig
		field  string
	}{
		{"blank target", model.SourceThreads, " ", nil, "target_key"},
		{"profile URL", model.SourceThreads, "https://threads.net/@user", nil, "target_key"},
		{"empty handle", model.SourceTikTok, "@", nil, "target_key"},
		{"handle whitespace", model.SourceTikTok, "two users", nil, "target_key"},
		{"handle config", model.SourceThreads, "user", &model.SeedChannelConfig{}, "channel_config"},
		{"YouTube handle", model.SourceYouTube, "@channel", nil, "target_key"},
		{"Facebook page URL", model.SourceFacebook, "https://facebook.com/thanhnien", nil, "target_key"},
		{"Facebook underscore", model.SourceFacebook, "page_name", nil, "target_key"},
		{"Facebook group without ID", model.SourceFacebook, "groups/", nil, "target_key"},
		{"Facebook group nested path", model.SourceFacebook, "groups/123/posts", nil, "target_key"},
		{"Facebook other path", model.SourceFacebook, "people/123", nil, "target_key"},
		{"Facebook config", model.SourceFacebook, "thanhnien", &model.SeedChannelConfig{}, "channel_config"},
		{"YouTube lower ID", model.SourceYouTube, "ucabsTV34JwALXKGMqHpvUiA", nil, "target_key"},
		{"YouTube News fields", model.SourceYouTube, "UCabsTV34JwALXKGMqHpvUiA", &model.SeedChannelConfig{PublisherID: "publisher"}, "channel_config"},
		{"News null", model.SourceNews, "news", nil, "channel_config"},
		{"News empty publisher", model.SourceNews, "news", &model.SeedChannelConfig{}, "channel_config.publisher_id"},
		{"News no RSS", model.SourceNews, "news", &model.SeedChannelConfig{PublisherID: "example.com"}, "channel_config"},
		{"News HTTP", model.SourceNews, "news", &model.SeedChannelConfig{PublisherID: "example.com", RSSIndexURL: seedPointer("http://example.com/rss")}, "channel_config.rss_index_url"},
		{"News credentials", model.SourceNews, "news", &model.SeedChannelConfig{PublisherID: "example.com", FeedURLs: []string{"https://user:password@example.com/rss"}}, "channel_config.feed_urls[0]"},
		{"News relative", model.SourceNews, "news", &model.SeedChannelConfig{PublisherID: "example.com", FeedURLs: []string{"/rss"}}, "channel_config.feed_urls[0]"},
		{"News duplicate URL", model.SourceNews, "news", &model.SeedChannelConfig{PublisherID: "example.com", FeedURLs: []string{"https://example.com/rss", " https://example.com/rss "}}, "channel_config.feed_urls[1]"},
		{"News invalid zone", model.SourceNews, "news", &model.SeedChannelConfig{PublisherID: "example.com", FeedURLs: []string{"https://example.com/rss"}, DefaultTimezone: seedPointer("Mars/City")}, "channel_config.default_timezone"},
		{"News Local zone", model.SourceNews, "news", &model.SeedChannelConfig{PublisherID: "example.com", FeedURLs: []string{"https://example.com/rss"}, DefaultTimezone: seedPointer("Local")}, "channel_config.default_timezone"},
		{"News bad prefix", model.SourceNews, "news", &model.SeedChannelConfig{PublisherID: "example.com", FeedURLs: []string{"https://example.com/rss"}, FeedPathPrefixes: []string{"rss/"}}, "channel_config.feed_path_prefixes[0]"},
		{"News duplicate prefix", model.SourceNews, "news", &model.SeedChannelConfig{PublisherID: "example.com", FeedURLs: []string{"https://example.com/rss"}, FeedPathPrefixes: []string{"/rss/", "/rss/"}}, "channel_config.feed_path_prefixes[1]"},
		{"News group", model.SourceNews, "news", &model.SeedChannelConfig{Group: seedPointer("news")}, "channel_config.group"},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			repository := &fakeSeedRepository{}
			_, err := newSeedTestService(t, repository).CreateSeedChannel(context.Background(), test.source,
				model.SeedChannelReplacement{TargetKey: test.target, DisplayName: "Name", ChannelConfig: test.config})
			var validation *model.ValidationError
			if !errors.As(err, &validation) || validation.Field != test.field {
				t.Fatalf("expected validation on %s, got %v", test.field, err)
			}
			if repository.calls != 0 {
				t.Fatal("invalid seed reached repository")
			}
		})
	}
}

// TestNewsNormalizationDoesNotMutateInput verifies independent config/list copies.
func TestNewsNormalizationDoesNotMutateInput(t *testing.T) {
	input := &model.SeedChannelConfig{PublisherID: " example.com ", FeedURLs: []string{" https://example.com/rss "},
		DefaultTimezone: seedPointer(" Asia/Ho_Chi_Minh "), FeedPathPrefixes: []string{" /rss/ "}}
	normalized, err := normalizeNewsConfig(input)
	if err != nil {
		t.Fatal(err)
	}
	if input.FeedURLs[0] != " https://example.com/rss " || input.FeedPathPrefixes[0] != " /rss/ " || *input.DefaultTimezone != " Asia/Ho_Chi_Minh " {
		t.Fatal("normalization mutated caller input")
	}
	if normalized.FeedURLs[0] != "https://example.com/rss" || normalized.FeedPathPrefixes[0] != "/rss/" || *normalized.DefaultTimezone != "Asia/Ho_Chi_Minh" {
		t.Fatalf("unexpected normalized config: %#v", normalized)
	}
}

// TestSeedURLValidation ensures optional seed URLs are trimmed and validated.
func TestSeedURLValidation(t *testing.T) {
	repository := &fakeSeedRepository{}
	service := newSeedTestService(t, repository)
	created, err := service.CreateSeedChannel(context.Background(), model.SourceThreads, model.SeedChannelReplacement{
		TargetKey: "example", DisplayName: "Example", URL: "  https://www.threads.com/@example  ", IsActive: true,
	})
	if err != nil {
		t.Fatalf("unexpected error for valid URL: %v", err)
	}
	if created.URL != "https://www.threads.com/@example" {
		t.Fatalf("expected trimmed URL, got %q", created.URL)
	}
	for _, bad := range []string{"javascript:alert(1)", "ftp://example.com", "https://user:pass@example.com"} {
		_, err := service.CreateSeedChannel(context.Background(), model.SourceThreads, model.SeedChannelReplacement{
			TargetKey: "example", DisplayName: "Example", URL: bad, IsActive: true,
		})
		var validation *model.ValidationError
		if !errors.As(err, &validation) || validation.Field != "url" {
			t.Fatalf("expected url validation error for %q, got %v", bad, err)
		}
	}
}

// TestSeedServiceOwnershipAndErrors verifies ID checks and wrapped error identity.
func TestSeedServiceOwnershipAndErrors(t *testing.T) {
	if _, err := NewSeedChannelService(nil); err == nil {
		t.Fatal("expected missing repository error")
	}
	repository := &fakeSeedRepository{}
	service := newSeedTestService(t, repository)
	input := model.SeedChannelReplacement{TargetKey: " @User ", DisplayName: " Name "}
	_, err := service.ReplaceSeedChannel(context.Background(), model.SourceThreads, "invalid", input)
	if !errors.Is(err, model.ErrInvalidSeedChannelID) || repository.calls != 0 {
		t.Fatalf("expected ID rejection, got %v", err)
	}
	_, err = service.CreateSeedChannel(context.Background(), model.Source("unknown"), input)
	if !errors.Is(err, model.ErrScraperNotFound) {
		t.Fatalf("expected source rejection, got %v", err)
	}
	for _, repositoryError := range []error{model.ErrSeedChannelNotFound, model.ErrDuplicateSeedChannel, model.ErrDatabaseUnavailable, context.Canceled} {
		repository.err = repositoryError
		_, err := service.ReplaceSeedChannel(context.Background(), model.SourceThreads, "019a0000-0000-7000-8000-000000000001", input)
		if !errors.Is(err, repositoryError) {
			t.Fatalf("lost replacement error identity: %v", err)
		}
		if repository.source != model.SourceThreads || repository.replacement.TargetKey != "user" {
			t.Fatalf("unexpected replacement arguments: %#v", repository)
		}
		_, err = service.CreateSeedChannel(context.Background(), model.SourceThreads, input)
		if !errors.Is(err, repositoryError) {
			t.Fatalf("lost create error identity: %v", err)
		}
	}
}

// TestSeedListValidation checks all invalid sort/page boundaries and overflow.
func TestSeedListValidation(t *testing.T) {
	for _, query := range []model.SeedChannelListOptions{
		{PageNumber: 0, PageSize: 20, Sort: model.SeedChannelSortDisplayName},
		{PageNumber: 1, PageSize: 0, Sort: model.SeedChannelSortDisplayName},
		{PageNumber: 1, PageSize: 101, Sort: model.SeedChannelSortDisplayName},
		{PageNumber: math.MaxInt64, PageSize: 100, Sort: model.SeedChannelSortDisplayName},
		{PageNumber: 1, PageSize: 20, Sort: "source"},
	} {
		repository := &fakeSeedRepository{}
		if _, err := newSeedTestService(t, repository).ListSeedChannels(context.Background(), model.SourceNews, query); err == nil || repository.calls != 0 {
			t.Fatalf("invalid query reached repository: %#v", query)
		}
	}
	repository := &fakeSeedRepository{err: model.ErrDatabaseUnavailable}
	_, err := newSeedTestService(t, repository).ListSeedChannels(context.Background(), model.SourceNews,
		model.SeedChannelListOptions{PageNumber: 1, PageSize: 20, Sort: model.SeedChannelSortCreatedAt})
	if !errors.Is(err, model.ErrDatabaseUnavailable) {
		t.Fatalf("lost list error identity: %v", err)
	}
}

// newSeedTestService constructs the domain service for unit tests.
func newSeedTestService(t *testing.T, repository SeedChannelRepository) *SeedChannelService {
	t.Helper()
	service, err := NewSeedChannelService(repository)
	if err != nil {
		t.Fatal(err)
	}
	return service
}

// seedPointer returns an independent scalar pointer for optional test fields.
func seedPointer[T any](value T) *T { return &value }

// Delete records source/ID and returns the configured error.
func (r *fakeSeedRepository) Delete(_ context.Context, source model.Source, id string) error {
	r.calls++
	r.source, r.id = source, id
	return r.err
}
