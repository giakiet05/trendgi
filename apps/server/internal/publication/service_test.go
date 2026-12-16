package publication

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"maps"
	"slices"
	"strings"
	"testing"
	"time"
)

// fakeStore is an in-memory Store for service and handler tests.
type fakeStore struct {
	rules    Rules
	topics   []TopicRecord
	trends   []TrendRecord
	evals    Evaluations
	evidence []EvidenceRecord
	volume   []VolumePoint
	counts   map[string]int64
	actions  []string
	failWith error
}

func (f *fakeStore) Rules(context.Context) (Rules, error) { return f.rules, f.failWith }
func (f *fakeStore) SaveRules(_ context.Context, rules Rules) error {
	f.rules = rules
	return f.failWith
}
func (f *fakeStore) Topics(context.Context) ([]TopicRecord, error) {
	return slices.Clone(f.topics), f.failWith
}
func (f *fakeStore) Trends(context.Context, []string) ([]TrendRecord, error) {
	return f.trends, f.failWith
}
func (f *fakeStore) Evaluations(context.Context, []string) (Evaluations, error) {
	return f.evals, f.failWith
}
func (f *fakeStore) Volume(context.Context, string, time.Time) ([]VolumePoint, error) {
	return f.volume, f.failWith
}
func (f *fakeStore) Evidence(_ context.Context, _ []string, limit int) ([]EvidenceRecord, error) {
	return f.evidence[:min(limit, len(f.evidence))], f.failWith
}
func (f *fakeStore) SourceCountsBetween(context.Context, time.Time, time.Time) (map[string]int64, error) {
	return f.counts, f.failWith
}
func (f *fakeStore) SetPublication(_ context.Context, topicID string, next Publication, action string, _ *string) error {
	if f.failWith != nil {
		return f.failWith
	}
	for i := range f.topics {
		if f.topics[i].ID == topicID {
			value := next
			f.topics[i].Publication = &value
			f.actions = append(f.actions, action)
			return nil
		}
	}
	return ErrTopicNotFound
}

var evaluatedAt = time.Date(2026, 12, 5, 7, 0, 0, 0, time.UTC)

// topic builds an analyzed live topic.
func topic(id, name string, keywords ...string) TopicRecord {
	return TopicRecord{ID: id, Name: "kw", AnalysisName: ptr(name), Scope: ptr("EVENT"), Summary: ptr("Tóm tắt chủ đề " + name),
		Keywords: keywords, Sources: map[string]int64{"news": 3, "tiktok": 2}, CreatedAt: evaluatedAt.Add(-72 * time.Hour),
		LastSeenAt: evaluatedAt, DocumentIDs: []string{"doc-1"}}
}

// newFixture builds a store with five topics covering the main placements.
func newFixture() *fakeStore {
	vang := topic("aaaa1111-0000-5000-8000-000000000001", "Giá vàng nhẫn lập đỉnh", "vàng", "giá")
	mua := topic("bbbb2222-0000-5000-8000-000000000002", "Mưa lớn gây ngập TP.HCM", "mưa", "ngập")
	risky := topic("cccc3333-0000-5000-8000-000000000003", "Tai nạn liên hoàn trên cao tốc")
	drama := topic("dddd4444-0000-5000-8000-000000000004", "Phát ngôn trên livestream của một nghệ sĩ")
	drama.Domain = ptr(DomainDrama)
	quiet := topic("eeee5555-0000-5000-8000-000000000005", "Giá vàng miếng", "vàng")
	return &fakeStore{
		rules:  DefaultRules(),
		topics: []TopicRecord{vang, mua, risky, drama, quiet},
		trends: []TrendRecord{
			{ID: "t-mua", TopicID: mua.ID, Status: "RISING", CreatedAt: evaluatedAt.Add(-30 * time.Hour), UpdatedAt: evaluatedAt,
				Development: ptr("Đợt 2: mưa trở lại giờ tan tầm"), Summary: ptr("Mưa trái mùa gây ngập."), KeyEvents: []string{"Ngập ở Bình Thạnh"},
				Entities: []string{"Bình Thạnh", "Nguyễn Văn A"}, SentimentChoice: ptr("NEGATIVE"), Risk: ptr("LOW"), EvidenceIDs: []string{"doc-9"},
				Waves: []WaveRecord{{Wave: 1, StartedAt: evaluatedAt.Add(-30 * time.Hour), PeakAt: ptr(evaluatedAt.Add(-25 * time.Hour))}, {Wave: 2, StartedAt: evaluatedAt.Add(-10 * time.Hour)}}},
			{ID: "t-risky", TopicID: risky.ID, Status: "STABLE", CreatedAt: evaluatedAt.Add(-5 * time.Hour), UpdatedAt: evaluatedAt, Risk: ptr("HIGH")},
			{ID: "t-quiet-old", TopicID: quiet.ID, Status: "ENDED", CreatedAt: evaluatedAt.Add(-200 * time.Hour), UpdatedAt: evaluatedAt.Add(-150 * time.Hour)},
			{ID: "t-dismissed", TopicID: vang.ID, Status: "DISMISSED", Dismissed: true, CreatedAt: evaluatedAt.Add(-3 * time.Hour), UpdatedAt: evaluatedAt},
			{ID: "t-vang", TopicID: vang.ID, Status: "STABLE", CreatedAt: evaluatedAt.Add(-8 * time.Hour), UpdatedAt: evaluatedAt, Risk: ptr("LOW")},
			{ID: "t-drama", TopicID: drama.ID, Status: "RISING", CreatedAt: evaluatedAt.Add(-4 * time.Hour), UpdatedAt: evaluatedAt, Risk: ptr("LOW")},
		},
		evals: Evaluations{At: evaluatedAt, HasEvaluated: true, PreviousAt: ptr(evaluatedAt.Add(-6 * time.Hour)),
			Current:  map[string]int64{vang.ID: 120, mua.ID: 300, risky.ID: 80, drama.ID: 60, quiet.ID: 4},
			Previous: map[string]int64{vang.ID: 150, mua.ID: 90}},
		evidence: []EvidenceRecord{
			{Source: "news", URL: "https://vnexpress.net/ngap.html", Title: ptr("Hơn 30 tuyến đường ngập"), Likes: ptr(int64(10))},
			{Source: "facebook", URL: "https://facebook.com/p/1", Title: ptr("Tổng hợp tuyến đường ngập"), DisplayName: ptr("Nguyễn Văn A"), Followers: ptr(int64(300))},
		},
		volume: []VolumePoint{{At: evaluatedAt.Add(-6 * time.Hour), Items: 90}, {At: evaluatedAt, Items: 300}},
		counts: map[string]int64{"news": 10},
	}
}

func newTestService(t *testing.T, store Store) *Service {
	t.Helper()
	service, err := NewService(store, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatal(err)
	}
	service.now = func() time.Time { return evaluatedAt.Add(time.Minute) }
	return service
}

func TestHotRankingAppliesRulesAndRanks(t *testing.T) {
	service := newTestService(t, newFixture())
	ranking, err := service.HotRanking(context.Background(), "", "")
	if err != nil {
		t.Fatal(err)
	}
	names := []string{}
	for _, entry := range ranking.Entries {
		names = append(names, entry.Name)
	}
	if !slices.Equal(names, []string{"Mưa lớn gây ngập TP.HCM", "Giá vàng nhẫn lập đỉnh", "Tai nạn liên hoàn trên cao tốc"}) {
		t.Fatalf("ranking = %v; Drama must wait, the quiet topic stays off, HIGH risk publishes by default", names)
	}
	first := ranking.Entries[0]
	if *first.Rank != 1 || *first.PreviousRank != 2 || first.Trend == nil || first.Trend.Status != "RISING" || first.Trend.Wave != 2 {
		t.Fatalf("first entry = %+v", first)
	}
	if first.Development == nil || *first.Development != "Đợt 2: mưa trở lại giờ tan tầm" || first.Slug != "mua-lon-gay-ngap-tp-hcm" {
		t.Fatalf("first entry story = %+v", first)
	}
	if ranking.Entries[1].Trend == nil || ranking.Entries[1].Trend.Status != "STABLE" {
		t.Fatalf("badge = %+v, want the open STABLE trend, never the dismissed one", ranking.Entries[1].Trend)
	}
	if ranking.EvaluatedAt == nil || *ranking.EvaluatedAt != "2026-12-05T07:00:00Z" {
		t.Fatalf("evaluated at = %v", ranking.EvaluatedAt)
	}
	filtered, err := service.HotRanking(context.Background(), "youtube", "")
	if err != nil || len(filtered.Entries) != 0 {
		t.Fatalf("source filter = %+v, %v", filtered.Entries, err)
	}
}

func TestTopicsThatNeverTrendedStayOff(t *testing.T) {
	ctx := context.Background()
	store := newFixture()
	busy := topic("12345678-0000-5000-8000-000000000009", "Bản tin thời sự tổng hợp")
	busy.Scope = ptr("GENERAL")
	store.topics = append(store.topics, busy)
	store.evals.Current[busy.ID] = 5000
	service := newTestService(t, store)
	ranking, err := service.HotRanking(ctx, "", "")
	if err != nil {
		t.Fatal(err)
	}
	for _, entry := range ranking.Entries {
		if entry.ShortID == "12345678" || entry.Trend == nil {
			t.Fatalf("ranking has a topic without an open trend: %+v", entry)
		}
	}
	if _, err := service.Topic(ctx, "12345678"); !errors.Is(err, ErrTopicNotFound) {
		t.Fatalf("topic page of a topic that never trended = %v, want not found", err)
	}
	if _, err := service.Apply(ctx, busy.ID, ActionApprove, "", ""); err != nil {
		t.Fatal(err)
	}
	if _, err := service.Topic(ctx, "12345678"); !errors.Is(err, ErrTopicNotFound) {
		t.Fatalf("approval must not publish a topic that never trended: %v", err)
	}
}

func TestPinnedTopicLeadsButKeepsRank(t *testing.T) {
	store := newFixture()
	service := newTestService(t, store)
	vang := store.topics[0].ID
	if _, err := service.Apply(context.Background(), vang, ActionPin, "kiet@example.com", ""); err != nil {
		t.Fatal(err)
	}
	ranking, err := service.HotRanking(context.Background(), "", "")
	if err != nil {
		t.Fatal(err)
	}
	if !ranking.Entries[0].Pinned || *ranking.Entries[0].Rank != 2 {
		t.Fatalf("pinned entry = %+v, want first in list with rank 2", ranking.Entries[0])
	}
	if store.topics[0].Publication.By != "kiet@example.com" || store.actions[0] != actionPin {
		t.Fatalf("stored = %+v / %v", store.topics[0].Publication, store.actions)
	}
}

func TestApplyActions(t *testing.T) {
	ctx := context.Background()
	store := newFixture()
	store.rules.HighRisk = HighRiskQueue
	service := newTestService(t, store)
	risky, drama, quiet := store.topics[2].ID, store.topics[3].ID, store.topics[4].ID

	summary, err := service.Summary(ctx)
	if err != nil || summary.Pending != 2 || summary.Live != 2 || summary.OldestPending == nil {
		t.Fatalf("summary = %+v, %v", summary, err)
	}
	if _, err := service.Apply(ctx, risky, ActionHide, "", "   "); !errors.Is(err, ErrInvalidAction) {
		t.Fatalf("hide without reason = %v", err)
	}
	row, err := service.Apply(ctx, risky, ActionApprove, "", "")
	if err != nil || row.Decision.Placement != PlacementRanked || row.Publication.By != defaultActorTag {
		t.Fatalf("approve = %+v, %v", row, err)
	}
	row, err = service.Apply(ctx, drama, ActionHide, "", "Chưa kiểm chứng")
	if err != nil || row.Decision.Reason != "hidden_by_admin" || *row.Publication.HiddenReason != "Chưa kiểm chứng" {
		t.Fatalf("hide = %+v, %v", row, err)
	}
	hidden, err := service.AdminTopics(ctx, ViewHidden)
	if err != nil || len(hidden) != 1 || hidden[0].ID != drama {
		t.Fatalf("hidden view = %+v, %v", hidden, err)
	}
	row, err = service.Apply(ctx, drama, ActionRestore, "", "")
	if err != nil || row.Decision.Placement != PlacementPending {
		t.Fatalf("restore = %+v, %v", row, err)
	}
	if _, err := service.Apply(ctx, quiet, ActionPin, "", ""); !errors.Is(err, ErrInvalidAction) {
		t.Fatalf("pinning an unranked topic = %v", err)
	}
	if _, err := service.Apply(ctx, "missing", ActionApprove, "", ""); !errors.Is(err, ErrTopicNotFound) {
		t.Fatalf("missing topic = %v", err)
	}
	if _, err := service.Apply(ctx, risky, Action("delete"), "", ""); !errors.Is(err, ErrInvalidAction) {
		t.Fatalf("unknown action = %v", err)
	}
	if _, err := service.AdminTopics(ctx, AdminView("all")); !errors.Is(err, ErrInvalidAction) {
		t.Fatalf("unknown view = %v", err)
	}
}

func TestPinLimit(t *testing.T) {
	ctx := context.Background()
	store := newFixture()
	for i := range 4 {
		extra := topic(strings.Repeat(string(rune('1'+i)), 8)+"-0000-5000-8000-000000000000", "Chủ đề phụ")
		store.topics = append(store.topics, extra)
		store.trends = append(store.trends, TrendRecord{ID: "t-extra-" + extra.ID, TopicID: extra.ID, Status: "RISING", CreatedAt: evaluatedAt, UpdatedAt: evaluatedAt})
		store.evals.Current[extra.ID] = 50
	}
	service := newTestService(t, store)
	for i := range MaxPinned {
		if _, err := service.Apply(ctx, store.topics[5+i].ID, ActionPin, "", ""); err != nil {
			t.Fatalf("pin %d: %v", i, err)
		}
	}
	if _, err := service.Apply(ctx, store.topics[8].ID, ActionPin, "", ""); !errors.Is(err, ErrPinLimit) {
		t.Fatalf("fourth pin = %v, want ErrPinLimit", err)
	}
}

func TestTopicPage(t *testing.T) {
	ctx := context.Background()
	store := newFixture()
	service := newTestService(t, store)
	page, err := service.Topic(ctx, "bbbb2222")
	if err != nil {
		t.Fatal(err)
	}
	if len(page.Waves) != 2 || page.Waves[0].Status != "ENDED" || page.Waves[1].Status != "RISING" || page.Waves[0].PeakAt == nil {
		t.Fatalf("waves = %+v", page.Waves)
	}
	if !slices.Equal(page.Entities, []string{"Bình Thạnh"}) || page.Sentiment == nil || *page.Sentiment != "NEGATIVE" {
		t.Fatalf("story = %+v / %v", page.Entities, page.Sentiment)
	}
	if len(page.Evidence) != 2 || page.Evidence[0].Channel != "vnexpress.net" || page.Evidence[1].Channel != "tài khoản công khai" {
		t.Fatalf("evidence = %+v", page.Evidence)
	}
	if page.Evidence[0].Interactions == nil || *page.Evidence[0].Interactions != 10 || page.Evidence[1].Interactions != nil {
		t.Fatalf("interactions = %v / %v", page.Evidence[0].Interactions, page.Evidence[1].Interactions)
	}
	if len(page.Volume) != 2 {
		t.Fatalf("volume = %+v", page.Volume)
	}
	quietPage, err := service.Topic(ctx, "eeee5555")
	if err != nil || len(quietPage.Waves) != 1 || quietPage.Waves[0].EndedAt == nil {
		t.Fatalf("archived topic page = %+v, %v", quietPage, err)
	}
	for _, short := range []string{"dddd4444", "ffffffff", "../x"} {
		if _, err := service.Topic(ctx, short); !errors.Is(err, ErrTopicNotFound) {
			t.Errorf("Topic(%q) = %v, want not found", short, err)
		}
	}
	vang := store.topics[0]
	store.topics[1].AbsorbedInto = ptr(vang.ID)
	service.invalidate()
	redirect, err := service.Topic(ctx, "bbbb2222")
	if err != nil || redirect.RedirectTo == nil || redirect.RedirectTo.ShortID != "aaaa1111" {
		t.Fatalf("absorbed topic = %+v, %v", redirect.RedirectTo, err)
	}
}

func TestArchiveDaySitemapAndStats(t *testing.T) {
	ctx := context.Background()
	service := newTestService(t, newFixture())
	archive, err := service.Archive(ctx, ArchiveFilter{}, 1)
	if err != nil || archive.Total != 4 || archive.Entries[0].Name != "Mưa lớn gây ngập TP.HCM" {
		t.Fatalf("archive featured = %+v, %v", archive, err)
	}
	recent, err := service.Archive(ctx, ArchiveFilter{Sort: "recent"}, 1)
	if err != nil || recent.Total != 4 || recent.Entries[0].Name != "Tai nạn liên hoàn trên cao tốc" {
		t.Fatalf("archive recent = %+v, %v", recent, err)
	}
	november, err := service.Archive(ctx, ArchiveFilter{Month: "2026-11"}, 1)
	if err != nil || november.Total != 1 || november.Entries[0].Name != "Giá vàng miếng" {
		t.Fatalf("archive november = %+v, %v", november, err)
	}
	activeOnly, err := service.Archive(ctx, ArchiveFilter{Status: "ACTIVE"}, 1)
	if err != nil || activeOnly.Total != 3 {
		t.Fatalf("archive active = %+v, %v", activeOnly, err)
	}
	endedOnly, err := service.Archive(ctx, ArchiveFilter{Status: "ENDED"}, 1)
	if err != nil || endedOnly.Total != 1 || endedOnly.Entries[0].Name != "Giá vàng miếng" {
		t.Fatalf("archive ended = %+v, %v", endedOnly, err)
	}
	searched, err := service.Archive(ctx, ArchiveFilter{Query: "vàng nhẫn"}, 1)
	if err != nil || searched.Total != 1 || searched.Entries[0].Name != "Giá vàng nhẫn lập đỉnh" {
		t.Fatalf("archive query = %+v, %v", searched, err)
	}
	day, err := service.Day(ctx, time.Date(2026, 12, 5, 0, 0, 0, 0, vietnam), 1)
	if err != nil || day.Total != 3 {
		t.Fatalf("day = %+v, %v", day, err)
	}
	sitemap, err := service.Sitemap(ctx)
	if err != nil || len(sitemap) != 4 {
		t.Fatalf("sitemap = %+v, %v", sitemap, err)
	}
	stats, err := service.TodayStats(ctx)
	if err != nil || stats.Date != "2026-12-05" || stats.Sources["news"] != 10 {
		t.Fatalf("stats = %+v, %v", stats, err)
	}
	if got := paginate(make([]PublicTopicCard, 45), 9); got.Page != 3 || len(got.Entries) != 5 || got.Pages != 3 {
		t.Fatalf("paginate = page %d, %d entries, %d pages", got.Page, len(got.Entries), got.Pages)
	}
}

func TestStorageErrorsPropagate(t *testing.T) {
	store := newFixture()
	store.failWith = ErrDatabaseUnavailable
	service := newTestService(t, store)
	if _, err := service.HotRanking(context.Background(), "", ""); !errors.Is(err, ErrDatabaseUnavailable) {
		t.Fatalf("ranking error = %v", err)
	}
}

// allowedKeys is the ADR-0046 allowlist of JSON keys a public response may contain.
var allowedKeys = map[string]bool{
	"short_id": true, "slug": true, "name": true, "domain": true, "rank": true, "previous_rank": true, "pinned": true, "items": true, "items_24h": true,
	"sources": true, "trend": true, "status": true, "wave": true, "development": true, "summary": true, "last_seen_at": true,
	"created_at": true, "keywords": true, "key_events": true, "timeline": true, "story_events": true, "major": true, "first_seen_at": true, "entities": true, "sentiment": true, "waves": true, "number": true, "started_at": true,
	"peak_at": true, "ended_at": true, "volume": true, "at": true, "evidence": true, "title": true, "source": true, "channel": true,
	"url": true, "published_at": true, "interactions": true, "comments": true, "text": true, "likes": true, "related": true, "redirect_to": true, "kind": true, "evaluated_at": true,
	"engagement": true, "views_total": true, "interactions_total": true, "posts_total": true, "posts_with_metrics": true, "by_source": true, "posts": true, "views": true,
	"score": true, "latest_score": true, "burst": true, "velocity": true, "spread": true, "coverage": true, "weights": true,
	"sentiment_breakdown": true, "positive": true, "neutral": true, "negative": true, "risk": true,
	"guidance": true, "marketing": true, "social_management": true, "stance": true, "probabilities": true, "rationale": true, "actions": true, "recommendations": true,
	"dynamics": true, "window_hours": true, "first_post_at": true, "first_source": true, "channels": true, "outside_seed_share": true, "top_channels_share": true, "source_shares": true, "windows": true, "start": true, "new_channels": true,
	"daily": true, "counts": true, "z_series": true, "z": true,
	"lifecycle": true, "share_24h": true, "pre_trend_share": true, "end_level": true,
	"previous_evaluated_at": true, "entries": true, "page": true, "pages": true, "total": true, "date": true, "updated_at": true,
	// Source keys appear as map keys under "sources".
	"news": true, "tiktok": true, "youtube": true, "facebook": true, "threads": true,
}

// collectKeys walks decoded JSON and returns every object key.
func collectKeys(value any, keys map[string]bool) {
	switch typed := value.(type) {
	case map[string]any:
		for key, child := range typed {
			keys[key] = true
			collectKeys(child, keys)
		}
	case []any:
		for _, child := range typed {
			collectKeys(child, keys)
		}
	}
}

func TestPublicResponsesOnlyContainAllowlistedKeys(t *testing.T) {
	ctx := context.Background()
	store := newFixture()
	// Fill every sensitive field the store can carry; none of it may reach a public response.
	store.trends[0].Risk = ptr("MEDIUM")
	store.evidence[1].Followers = ptr(int64(500_000))
	store.topics[1].Publication = &Publication{Mode: ModeApproved, By: "admin@example.com", HiddenReason: ptr("internal note")}
	service := newTestService(t, store)
	ranking, _ := service.HotRanking(ctx, "", "")
	page, _ := service.Topic(ctx, "bbbb2222")
	archive, _ := service.Archive(ctx, ArchiveFilter{}, 1)
	sitemap, _ := service.Sitemap(ctx)
	stats, _ := service.TodayStats(ctx)
	for name, response := range map[string]any{"ranking": ranking, "topic": page, "archive": archive, "sitemap": sitemap, "stats": stats} {
		raw, err := json.Marshal(response)
		if err != nil {
			t.Fatal(err)
		}
		for _, secret := range []string{"admin@example.com", "internal note", "publication", "on_story"} {
			if strings.Contains(string(raw), secret) {
				t.Errorf("%s response leaks %q", name, secret)
			}
		}
		var decoded any
		if err := json.Unmarshal(raw, &decoded); err != nil {
			t.Fatal(err)
		}
		keys := map[string]bool{}
		collectKeys(decoded, keys)
		for key := range maps.Keys(keys) {
			if !allowedKeys[key] {
				t.Errorf("%s response has key %q outside the allowlist", name, key)
			}
		}
	}
}

func TestArchivedRevertedGeneralTopicPreservesEndedTrendTitle(t *testing.T) {
	ctx := context.Background()
	store := newFixture()
	reverted := topic("ffff6666-0000-5000-8000-000000000006", "Âm nhạc", "sơn tùng", "mv")
	reverted.Scope = ptr("GENERAL")
	overridden := topic("ffff7777-0000-5000-8000-000000000007", "Thị trường ô tô", "outlander")
	overridden.Scope = ptr("GENERAL")
	overridden.NameOverride = ptr("Tiêu đề admin chốt")
	store.topics = append(store.topics, reverted, overridden)
	store.trends = append(store.trends,
		TrendRecord{
			ID: "t-mv", TopicID: reverted.ID, Title: "MV SUPERCAR của Sơn Tùng M-TP",
			Status: "ENDED", CreatedAt: evaluatedAt.Add(-48 * time.Hour), UpdatedAt: evaluatedAt.Add(-12 * time.Hour),
		},
		TrendRecord{
			ID: "t-car", TopicID: overridden.ID, Title: "Mitsubishi Outlander thế hệ mới",
			Status: "ENDED", CreatedAt: evaluatedAt.Add(-48 * time.Hour), UpdatedAt: evaluatedAt.Add(-12 * time.Hour),
		},
	)
	service := newTestService(t, store)

	archive, err := service.Archive(ctx, ArchiveFilter{Status: "ENDED"}, 1)
	if err != nil {
		t.Fatal(err)
	}
	namesByShort := map[string]string{}
	for _, entry := range archive.Entries {
		namesByShort[entry.ShortID] = entry.Name
	}
	if got := namesByShort["ffff6666"]; got != "MV SUPERCAR của Sơn Tùng M-TP" {
		t.Fatalf("archived reverted GENERAL topic name = %q, want ended trend title", got)
	}
	if got := namesByShort["ffff7777"]; got != "Tiêu đề admin chốt" {
		t.Fatalf("manual NameOverride must win, got %q", got)
	}
	page, err := service.Topic(ctx, "ffff6666")
	if err != nil {
		t.Fatal(err)
	}
	if page.Name != "MV SUPERCAR của Sơn Tùng M-TP" || page.Slug != "mv-supercar-cua-son-tung-m-tp" {
		t.Fatalf("detail page = %q / %q", page.Name, page.Slug)
	}
}
