package service

import (
	"context"
	"io"
	"log/slog"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/proposal/model"
	scrapermodel "github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// backtestSeries is the namespace of a backtest proposal in the sweep tests.
var backtestSeries = "bt-series"

// sweepNow is the fixed clock of the sweep tests.
var sweepNow = time.Date(2026, 11, 30, 12, 0, 0, 0, time.UTC)

// fakePolicies stores one policy in memory.
type fakePolicies struct{ policy model.Policy }

func (f *fakePolicies) Current(context.Context, time.Time) (model.Policy, error) {
	return f.policy, nil
}

func (f *fakePolicies) Replace(_ context.Context, expected int64, policy model.Policy, now time.Time) (model.Policy, error) {
	if expected != f.policy.Revision {
		return model.Policy{}, model.ErrPolicyConflict
	}
	policy.Revision, policy.UpdatedAt = expected+1, now
	f.policy = policy
	return policy, nil
}

// fakePending keeps pending and expired proposals and records expiries and deletes.
type fakePending struct {
	items        []model.KeywordProposal
	expiredItems []model.KeywordProposal
	expired      map[string]model.ExpiredReason
	deleted      []string
}

func (f *fakePending) PendingProposals(context.Context) ([]model.KeywordProposal, error) {
	return f.items, nil
}

func (f *fakePending) ExpiredProposals(context.Context) ([]model.KeywordProposal, error) {
	return f.expiredItems, nil
}

func (f *fakePending) Decide(_ context.Context, id string, _ int64, decision model.Decision) (model.KeywordProposal, error) {
	f.expired[id] = decision.ExpiredReason
	return model.KeywordProposal{ID: id, Status: decision.Status}, nil
}

func (f *fakePending) Delete(_ context.Context, id string) error {
	f.deleted = append(f.deleted, id)
	return nil
}

// fakeLifecycle keeps keywords and records saves and deletes.
type fakeLifecycle struct {
	items   []scrapermodel.ScraperKeyword
	saved   map[string]scrapermodel.ScraperKeyword
	deleted []string
}

func (f *fakeLifecycle) FindAll(context.Context) ([]scrapermodel.ScraperKeyword, error) {
	return f.items, nil
}

func (f *fakeLifecycle) SaveLifecycle(_ context.Context, keyword scrapermodel.ScraperKeyword) error {
	f.saved[keyword.ID] = keyword
	return nil
}

func (f *fakeLifecycle) Delete(_ context.Context, id string) error {
	f.deleted = append(f.deleted, id)
	return nil
}

// fakeActivity serves topic, crawl and hit state.
type fakeActivity struct {
	lastSeen  map[string]time.Time
	processed *time.Time
	crawls    []model.Crawl
	hits      map[string]int64
}

func (f *fakeActivity) TopicsLastSeen(context.Context, []string) (map[string]time.Time, error) {
	return f.lastSeen, nil
}

func (f *fakeActivity) ProcessedUntil(context.Context) (*time.Time, error) { return f.processed, nil }

func (f *fakeActivity) FinishedCrawls(_ context.Context, _ scrapermodel.Source, _ time.Time, until time.Time) ([]model.Crawl, error) {
	found := []model.Crawl{}
	for _, crawl := range f.crawls {
		if !crawl.FinishedAt.After(until) {
			found = append(found, crawl)
		}
	}
	return found, nil
}

func (f *fakeActivity) TopicHits(_ context.Context, _ scrapermodel.Source, _ string, crawl model.Crawl, _ string) (int64, error) {
	return f.hits[crawl.ID], nil
}

// newTestSweeper wires fakes with the default policy changed by edit.
func newTestSweeper(t *testing.T, edit func(*model.Policy), pending *fakePending, keywords *fakeLifecycle, activity *fakeActivity) *Sweeper {
	t.Helper()
	policy := model.DefaultPolicy()
	if edit != nil {
		edit(&policy)
	}
	sweeper, err := NewSweeper(&fakePolicies{policy: policy}, pending, keywords, activity, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatal(err)
	}
	sweeper.now = func() time.Time { return sweepNow }
	return sweeper
}

// topicKeyword builds an active TOPIC keyword turned on at liveSince.
func topicKeyword(id, topicID string, liveSince time.Time) scrapermodel.ScraperKeyword {
	return scrapermodel.ScraperKeyword{ID: id, Source: scrapermodel.SourceTikTok, Query: "q " + id, IsActive: true, CreatedAt: liveSince,
		Origin: scrapermodel.KeywordOrigin{Type: scrapermodel.KeywordOriginTopic, TopicID: &topicID}}
}

func TestSweepExpiresPendingProposals(t *testing.T) {
	pending := &fakePending{expired: map[string]model.ExpiredReason{}, items: []model.KeywordProposal{
		{ID: "old", TopicID: "t1", CreatedByRunID: "r1", CreatedAt: sweepNow.Add(-25 * time.Hour)},
		{ID: "dormant", TopicID: "t2", CreatedByRunID: "r1", CreatedAt: sweepNow.Add(-2 * time.Hour)},
		{ID: "superseded", TopicID: "t3", CreatedByRunID: "r1", CreatedAt: sweepNow.Add(-3 * time.Hour)},
		{ID: "newest", TopicID: "t3", CreatedByRunID: "r2", CreatedAt: sweepNow.Add(-1 * time.Hour)},
		{ID: "fresh", TopicID: "t4", CreatedByRunID: "r2", CreatedAt: sweepNow.Add(-1 * time.Hour)},
		{ID: "unknown-topic", TopicID: "t9", CreatedByRunID: "r2", CreatedAt: sweepNow.Add(-1 * time.Hour)},
		// A backtest proposal past every limit stays as it is: the sweep only manages live proposals (ADR-0038).
		{ID: "backtest", TopicID: "t1", CreatedByRunID: "r0", Namespace: &backtestSeries, CreatedAt: sweepNow.Add(-90 * time.Hour)},
	}}
	activity := &fakeActivity{lastSeen: map[string]time.Time{
		"t1": sweepNow, "t2": sweepNow.Add(-30 * time.Hour), "t3": sweepNow.Add(-time.Hour), "t4": sweepNow.Add(-23 * time.Hour),
	}}
	sweeper := newTestSweeper(t, nil, pending, &fakeLifecycle{saved: map[string]scrapermodel.ScraperKeyword{}}, activity)

	result, err := sweeper.Sweep(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	want := map[string]model.ExpiredReason{"old": model.ExpiredTTL, "dormant": model.ExpiredTopicInactive, "superseded": model.ExpiredSuperseded}
	if len(pending.expired) != len(want) || result.ProposalsExpired != len(want) {
		t.Fatalf("expired = %v, result = %+v", pending.expired, result)
	}
	for id, reason := range want {
		if pending.expired[id] != reason {
			t.Errorf("%s expired with %q, want %q", id, pending.expired[id], reason)
		}
	}
}

func TestSweepDisablesTopicKeywordsByRule(t *testing.T) {
	processed := sweepNow.Add(-time.Hour)
	keywords := &fakeLifecycle{saved: map[string]scrapermodel.ScraperKeyword{}, items: []scrapermodel.ScraperKeyword{
		topicKeyword("ttl", "t1", sweepNow.Add(-8*24*time.Hour)),
		topicKeyword("inactive", "t2", sweepNow.Add(-2*24*time.Hour)),
		topicKeyword("empty", "t1", sweepNow.Add(-2*24*time.Hour)),
		topicKeyword("hit", "t1", sweepNow.Add(-2*24*time.Hour)),
		{ID: "user", Source: scrapermodel.SourceTikTok, Query: "user", IsActive: true, CreatedAt: sweepNow.Add(-60 * 24 * time.Hour),
			Origin: scrapermodel.KeywordOrigin{Type: scrapermodel.KeywordOriginUser}},
	}}
	crawls := []model.Crawl{}
	for index := range 4 {
		finished := sweepNow.Add(-time.Duration(30-index*6) * time.Hour)
		id := string(rune('a' + index))
		crawls = append(crawls, model.Crawl{ID: id, StartedAt: finished.Add(-time.Hour), FinishedAt: finished,
			Queries: map[string]bool{"q empty": true, "q hit": true}})
	}
	// Both shared keywords hit in crawl "d" only.
	activity := &fakeActivity{processed: &processed, crawls: crawls, hits: map[string]int64{"d": 2},
		lastSeen: map[string]time.Time{"t1": sweepNow, "t2": sweepNow.Add(-49 * time.Hour)}}
	sweeper := newTestSweeper(t, func(p *model.Policy) { p.KeywordTTLHours = 7 * 24 }, &fakePending{expired: map[string]model.ExpiredReason{}}, keywords, activity)

	result, err := sweeper.Sweep(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	reasons := map[string]scrapermodel.KeywordStopReason{"ttl": scrapermodel.KeywordStopTTL, "inactive": scrapermodel.KeywordStopTopicInactive}
	for id, reason := range reasons {
		saved, ok := keywords.saved[id]
		if !ok || saved.IsActive || saved.DisabledReason != reason || saved.DisabledAt == nil {
			t.Errorf("%s = %+v, want disabled by %s", id, saved, reason)
		}
	}
	// Crawl "d" hit for both shared keywords, so neither reaches four empty crawls in a row.
	if saved := keywords.saved["empty"]; !saved.IsActive || saved.EmptyCrawls != 0 || saved.ItemsIntoTopic != 2 || saved.EvaluatedUntil == nil {
		t.Errorf("empty = %+v", saved)
	}
	if _, ok := keywords.saved["user"]; ok {
		t.Error("user keyword without expiry must not change")
	}
	if result.KeywordsDisabled != 2 || result.CrawlsEvaluated != 8 {
		t.Errorf("result = %+v", result)
	}
}

func TestSweepCountsEmptyCrawlStreak(t *testing.T) {
	processed := sweepNow.Add(-3 * time.Hour)
	keyword := topicKeyword("empty", "t1", sweepNow.Add(-2*24*time.Hour))
	crawls := []model.Crawl{}
	for index := range 6 {
		finished := sweepNow.Add(-time.Duration(30-index*6) * time.Hour)
		crawls = append(crawls, model.Crawl{ID: string(rune('a' + index)), StartedAt: finished.Add(-time.Hour), FinishedAt: finished,
			Queries: map[string]bool{keyword.Query: true}})
	}
	keywords := &fakeLifecycle{saved: map[string]scrapermodel.ScraperKeyword{}, items: []scrapermodel.ScraperKeyword{keyword}}
	activity := &fakeActivity{processed: &processed, crawls: crawls, hits: map[string]int64{"a": 1},
		lastSeen: map[string]time.Time{"t1": sweepNow}}
	sweeper := newTestSweeper(t, func(p *model.Policy) { p.KeywordTTLHours = 7 * 24 }, &fakePending{expired: map[string]model.ExpiredReason{}}, keywords, activity)

	if _, err := sweeper.Sweep(context.Background()); err != nil {
		t.Fatal(err)
	}
	saved := keywords.saved["empty"]
	if saved.IsActive || saved.DisabledReason != scrapermodel.KeywordStopEmptyCrawls || saved.EmptyCrawls != 4 || saved.LastHitAt == nil {
		t.Fatalf("saved = %+v", saved)
	}
	// The crawl that finished after the processing run started is not judged yet.
	if !saved.EvaluatedUntil.Equal(crawls[4].FinishedAt) {
		t.Errorf("evaluated until %v, want %v", saved.EvaluatedUntil, crawls[4].FinishedAt)
	}
}

func TestSweepNotifyFlagsWithoutDisabling(t *testing.T) {
	keywords := &fakeLifecycle{saved: map[string]scrapermodel.ScraperKeyword{},
		items: []scrapermodel.ScraperKeyword{topicKeyword("ttl", "t1", sweepNow.Add(-8*24*time.Hour))}}
	sweeper := newTestSweeper(t, func(p *model.Policy) { p.Action = model.ActionNotify },
		&fakePending{expired: map[string]model.ExpiredReason{}}, keywords, &fakeActivity{lastSeen: map[string]time.Time{"t1": sweepNow}})

	result, err := sweeper.Sweep(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	saved := keywords.saved["ttl"]
	if !saved.IsActive || saved.FlaggedReason != scrapermodel.KeywordStopTTL || result.KeywordsFlagged != 1 {
		t.Fatalf("saved = %+v, result = %+v", saved, result)
	}
}

func TestSweepDeletesOnlyArchivedKeywordsAfterRetention(t *testing.T) {
	longAgo := sweepNow.Add(-8 * 24 * time.Hour)
	recent := sweepNow.Add(-24 * time.Hour)
	expired := topicKeyword("expired", "t1", longAgo)
	expired.IsActive, expired.ArchivedAt, expired.DisabledAt, expired.DisabledReason = false, &longAgo, &longAgo, scrapermodel.KeywordStopTTL
	waiting := topicKeyword("waiting", "t1", longAgo)
	waiting.IsActive, waiting.ArchivedAt, waiting.DisabledAt, waiting.DisabledReason = false, &recent, &recent, scrapermodel.KeywordStopTTL
	manual := topicKeyword("manual", "t1", longAgo)
	manual.IsActive, manual.DisabledAt, manual.DisabledReason = false, &longAgo, scrapermodel.KeywordStopManual
	keywords := &fakeLifecycle{saved: map[string]scrapermodel.ScraperKeyword{}, items: []scrapermodel.ScraperKeyword{expired, waiting, manual}}
	oldDecided := sweepNow.Add(-8 * 24 * time.Hour)
	recentDecided := sweepNow.Add(-24 * time.Hour)
	pending := &fakePending{
		expired: map[string]model.ExpiredReason{},
		expiredItems: []model.KeywordProposal{
			{ID: "prop-old", Status: model.StatusExpired, DecidedAt: &oldDecided},
			{ID: "prop-recent", Status: model.StatusExpired, DecidedAt: &recentDecided},
			{ID: "prop-bt", Status: model.StatusExpired, DecidedAt: &oldDecided, Namespace: &backtestSeries},
		},
	}
	sweeper := newTestSweeper(t, nil, pending, keywords, &fakeActivity{})

	res, err := sweeper.Sweep(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if len(keywords.deleted) != 1 || keywords.deleted[0] != "expired" || res.KeywordsDeleted != 1 {
		t.Fatalf("deleted keywords = %v, result = %+v", keywords.deleted, res)
	}
	if len(pending.deleted) != 1 || pending.deleted[0] != "prop-old" || res.ProposalsDeleted != 1 {
		t.Fatalf("deleted proposals = %v, result = %+v", pending.deleted, res)
	}
}

func TestSweepDoesNothingWhenDisabled(t *testing.T) {
	pending := &fakePending{expired: map[string]model.ExpiredReason{},
		items: []model.KeywordProposal{{ID: "old", TopicID: "t1", CreatedAt: sweepNow.Add(-48 * time.Hour)}}}
	sweeper := newTestSweeper(t, func(p *model.Policy) { p.SweepEnabled = false }, pending,
		&fakeLifecycle{saved: map[string]scrapermodel.ScraperKeyword{}}, &fakeActivity{})
	if _, err := sweeper.Sweep(context.Background()); err != nil {
		t.Fatal(err)
	}
	if len(pending.expired) != 0 {
		t.Fatalf("expired = %v", pending.expired)
	}
}

func TestUpdatePolicyValidatesAndChecksRevision(t *testing.T) {
	sweeper := newTestSweeper(t, nil, &fakePending{}, &fakeLifecycle{}, &fakeActivity{})
	bad := model.DefaultPolicy()
	bad.Action = "UNKNOWN"
	if _, err := sweeper.UpdatePolicy(context.Background(), 0, bad); err == nil {
		t.Fatal("invalid action must fail")
	}
	good := model.DefaultPolicy()
	good.KeywordTTLHours = 48
	stored, err := sweeper.UpdatePolicy(context.Background(), 0, good)
	if err != nil || stored.Revision != 1 || stored.KeywordTTLHours != 48 {
		t.Fatalf("stored = %+v, err = %v", stored, err)
	}
	if _, err := sweeper.UpdatePolicy(context.Background(), 0, good); err == nil {
		t.Fatal("stale revision must conflict")
	}
}

func TestSweepDefault24HourTTLArchivesAndRestoredProposalResetsTTL(t *testing.T) {
	restoredRecently := sweepNow.Add(-2 * time.Hour)
	pending := &fakePending{
		expired: map[string]model.ExpiredReason{},
		items: []model.KeywordProposal{
			{ID: "restored", TopicID: "t1", CreatedAt: sweepNow.Add(-72 * time.Hour), RestoredAt: &restoredRecently},
		},
	}
	keywords := &fakeLifecycle{
		saved: map[string]scrapermodel.ScraperKeyword{},
		items: []scrapermodel.ScraperKeyword{
			topicKeyword("expired-24h", "t1", sweepNow.Add(-25*time.Hour)),
			topicKeyword("fresh-12h", "t1", sweepNow.Add(-12*time.Hour)),
		},
	}
	sweeper := newTestSweeper(t, nil, pending, keywords, &fakeActivity{lastSeen: map[string]time.Time{"t1": sweepNow}})
	result, err := sweeper.Sweep(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if len(pending.expired) != 0 {
		t.Fatalf("restored proposal must not expire early: %v", pending.expired)
	}
	saved, ok := keywords.saved["expired-24h"]
	if !ok || saved.IsActive || saved.ArchivedAt == nil || saved.DisabledReason != scrapermodel.KeywordStopTTL || result.KeywordsDisabled != 1 {
		t.Fatalf("24h keyword = %+v, result = %+v", saved, result)
	}
	if _, ok := keywords.saved["fresh-12h"]; ok {
		t.Fatal("12h keyword must remain active")
	}
}

func TestActiveTopicKeywordsCountsLikeTheCap(t *testing.T) {
	stopped := capKeyword("stopped", "topic-1", "đã dừng", 1)
	stopped.IsActive = false
	user := capKeyword("user", "topic-1", "người dùng thêm", 1)
	user.Origin = scrapermodel.KeywordOrigin{Type: scrapermodel.KeywordOriginUser}
	sweeper := newTestSweeper(t, nil, &fakePending{}, &fakeLifecycle{items: []scrapermodel.ScraperKeyword{
		capKeyword("threads", "topic-1", "bão số 3", 1), capKeyword("tiktok", "topic-1", "bão số 3", 1),
		capKeyword("other", "topic-2", "lũ quét", 1), stopped, user,
	}}, &fakeActivity{})
	count, err := sweeper.ActiveTopicKeywords(context.Background())
	if err != nil || count != 2 {
		t.Fatalf("count = %d, err = %v, want 2: sources count once, stopped and user keywords do not", count, err)
	}
}
