package service

import (
	"context"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/proposal/model"
	scrapermodel "github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

const proposalID = "6f1c2c43-5d0e-5b7e-9a51-0e5d4f3b2a10"

// fakeProposals keeps proposals in memory and applies the same CAS rule as MongoDB.
type fakeProposals struct {
	items   map[string]model.KeywordProposal
	decided int
}

func (f *fakeProposals) List(_ context.Context, options model.ListOptions) (model.Page, error) {
	items := []model.KeywordProposal{}
	for _, item := range f.items {
		if options.Status == "" || item.Status == options.Status {
			items = append(items, item)
		}
	}
	return model.Page{Items: items, TotalItems: int64(len(items))}, nil
}

func (f *fakeProposals) FindByID(_ context.Context, id string) (model.KeywordProposal, error) {
	item, ok := f.items[id]
	if !ok {
		return item, model.ErrProposalNotFound
	}
	return item, nil
}

func (f *fakeProposals) Decide(_ context.Context, id string, expected int64, decision model.Decision) (model.KeywordProposal, error) {
	item, ok := f.items[id]
	if !ok {
		return item, model.ErrProposalNotFound
	}
	if item.Status != model.StatusPending || item.Revision != expected {
		return item, model.ErrDecisionConflict
	}
	item.Status, item.DecidedAt, item.Keywords, item.Revision = decision.Status, &decision.DecidedAt, decision.Keywords, item.Revision+1
	f.items[id] = item
	f.decided++
	return item, nil
}

func (f *fakeProposals) Restore(_ context.Context, id string, expected int64, now time.Time) (model.KeywordProposal, error) {
	item, ok := f.items[id]
	if !ok {
		return item, model.ErrProposalNotFound
	}
	if item.Status != model.StatusExpired || item.Revision != expected {
		return item, model.ErrDecisionConflict
	}
	item.Status = model.StatusPending
	item.DecidedAt = nil
	item.ExpiredReason = ""
	item.RestoredAt = &now
	item.Revision++
	f.items[id] = item
	return item, nil
}

// fakeKeywords enforces the unique source/query rule of scraper_keywords.
type fakeKeywords struct {
	items     map[string]scrapermodel.ScraperKeyword
	createErr error
}

func key(source scrapermodel.Source, query string) string { return string(source) + "|" + query }

func (f *fakeKeywords) Create(_ context.Context, keyword scrapermodel.ScraperKeyword) (scrapermodel.ScraperKeyword, error) {
	if f.createErr != nil {
		return keyword, f.createErr
	}
	if _, ok := f.items[key(keyword.Source, keyword.Query)]; ok {
		return keyword, fmt.Errorf("create keyword: %w", scrapermodel.ErrDuplicateKeyword)
	}
	f.items[key(keyword.Source, keyword.Query)] = keyword
	return keyword, nil
}

func (f *fakeKeywords) FindByQuery(_ context.Context, source scrapermodel.Source, query string) (scrapermodel.ScraperKeyword, error) {
	keyword, ok := f.items[key(source, query)]
	if !ok {
		return keyword, scrapermodel.ErrKeywordNotFound
	}
	return keyword, nil
}

func (f *fakeKeywords) SaveLifecycle(_ context.Context, keyword scrapermodel.ScraperKeyword) error {
	f.items[key(keyword.Source, keyword.Query)] = keyword
	return nil
}

func newService(t *testing.T) (*Service, *fakeProposals, *fakeKeywords) {
	t.Helper()
	proposals := &fakeProposals{items: map[string]model.KeywordProposal{proposalID: {
		ID: proposalID, TopicID: "topic-1", Query: "bão yagi", Status: model.StatusPending, TopicName: "Bão Yagi", Coherence: "COHERENT",
	}}}
	keywords := &fakeKeywords{items: map[string]scrapermodel.ScraperKeyword{
		key(scrapermodel.SourceTikTok, "bão yagi"): {ID: "existing-tiktok", Source: scrapermodel.SourceTikTok, Query: "bão yagi", IsActive: true},
	}}
	svc, err := New(proposals, keywords, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatal(err)
	}
	svc.now = func() time.Time { return time.Date(2026, 11, 15, 8, 0, 0, 123456789, time.UTC) }
	return svc, proposals, keywords
}

func TestApproveCreatesTopicKeywordsAndLinksExisting(t *testing.T) {
	svc, proposals, keywords := newService(t)
	approved, err := svc.Approve(context.Background(), proposalID, []scrapermodel.Source{scrapermodel.SourceThreads, scrapermodel.SourceTikTok}, 0)
	if err != nil {
		t.Fatal(err)
	}
	if approved.Status != model.StatusApproved || approved.Revision != 1 || approved.DecidedAt == nil || approved.DecidedAt.Nanosecond() != 123000000 {
		t.Fatalf("unexpected decision: %+v", approved)
	}
	created := keywords.items[key(scrapermodel.SourceThreads, "bão yagi")]
	if !created.IsActive || created.Origin.Type != scrapermodel.KeywordOriginTopic || created.Origin.TopicID == nil || *created.Origin.TopicID != "topic-1" {
		t.Fatalf("keyword not created with topic origin: %+v", created)
	}
	if created.Origin.TopicName == nil || *created.Origin.TopicName != "Bão Yagi" {
		t.Fatalf("keyword does not keep the topic name of the approval: %+v", created.Origin)
	}
	want := []model.LinkedKeyword{{Source: scrapermodel.SourceThreads, KeywordID: created.ID, Created: true},
		{Source: scrapermodel.SourceTikTok, KeywordID: "existing-tiktok", Created: false}}
	if fmt.Sprint(approved.Keywords) != fmt.Sprint(want) {
		t.Fatalf("linked keywords = %+v, want %+v", approved.Keywords, want)
	}
	// Replaying the same approval returns the stored decision without writing again.
	replayed, err := svc.Approve(context.Background(), proposalID, []scrapermodel.Source{scrapermodel.SourceThreads}, 0)
	if err != nil || replayed.Revision != 1 || proposals.decided != 1 {
		t.Fatalf("replay: %+v %v decided=%d", replayed, err, proposals.decided)
	}
	if _, err := svc.Reject(context.Background(), proposalID, 1); !errors.Is(err, model.ErrDecisionConflict) {
		t.Fatalf("rejecting an approved proposal: %v", err)
	}
}

func TestRejectAndConflicts(t *testing.T) {
	svc, proposals, keywords := newService(t)
	if _, err := svc.Reject(context.Background(), proposalID, 3); !errors.Is(err, model.ErrDecisionConflict) {
		t.Fatalf("stale revision: %v", err)
	}
	rejected, err := svc.Reject(context.Background(), proposalID, 0)
	if err != nil || rejected.Status != model.StatusRejected || rejected.Revision != 1 || len(rejected.Keywords) != 0 {
		t.Fatalf("reject: %+v %v", rejected, err)
	}
	if replayed, err := svc.Reject(context.Background(), proposalID, 0); err != nil || replayed.Revision != 1 || proposals.decided != 1 {
		t.Fatalf("reject replay: %+v %v", replayed, err)
	}
	if _, err := svc.Approve(context.Background(), proposalID, []scrapermodel.Source{scrapermodel.SourceThreads}, 1); !errors.Is(err, model.ErrDecisionConflict) {
		t.Fatalf("approving a rejected proposal: %v", err)
	}
	if _, ok := keywords.items[key(scrapermodel.SourceThreads, "bão yagi")]; ok {
		t.Fatal("a rejected proposal created a keyword")
	}
}

func TestInputValidationAndErrors(t *testing.T) {
	svc, _, keywords := newService(t)
	ctx := context.Background()
	if _, err := svc.Approve(ctx, "not-a-uuid", []scrapermodel.Source{scrapermodel.SourceThreads}, 0); !errors.Is(err, model.ErrInvalidID) {
		t.Fatalf("invalid id: %v", err)
	}
	if _, err := svc.Reject(ctx, "6F1C2C43-5D0E-5B7E-9A51-0E5D4F3B2A10", 0); !errors.Is(err, model.ErrInvalidID) {
		t.Fatalf("non-canonical id: %v", err)
	}
	var validation *model.ValidationError
	if _, err := svc.Approve(ctx, proposalID, []scrapermodel.Source{scrapermodel.SourceNews}, 0); !errors.As(err, &validation) {
		t.Fatalf("news source: %v", err)
	}
	if _, err := svc.Reject(ctx, "6f1c2c43-5d0e-5b7e-9a51-0e5d4f3b2a11", 0); !errors.Is(err, model.ErrProposalNotFound) {
		t.Fatalf("missing proposal: %v", err)
	}
	keywords.createErr = errors.Join(scrapermodel.ErrDatabaseUnavailable, errors.New("socket closed"))
	if _, err := svc.Approve(ctx, proposalID, []scrapermodel.Source{scrapermodel.SourceThreads}, 0); !errors.Is(err, model.ErrDatabaseUnavailable) {
		t.Fatalf("keyword database failure: %v", err)
	}
	if _, err := svc.List(ctx, model.ListOptions{Status: "DONE", PageNumber: 1, PageSize: 20}); !errors.As(err, &validation) {
		t.Fatalf("list validation: %v", err)
	}
	page, err := svc.List(ctx, model.ListOptions{Status: model.StatusPending, PageNumber: 1, PageSize: 20})
	if err != nil || page.TotalItems != 1 {
		t.Fatalf("list: %+v %v", page, err)
	}
	if _, err := New(nil, keywords, slog.Default()); err == nil {
		t.Fatal("nil repository accepted")
	}
}

func TestBacktestProposalsCannotBeDecided(t *testing.T) {
	svc, proposals, keywords := newService(t)
	series := "bt-66k-v08-episode"
	item := proposals.items[proposalID]
	item.Namespace = &series
	proposals.items[proposalID] = item
	if _, err := svc.Approve(context.Background(), proposalID, []scrapermodel.Source{scrapermodel.SourceThreads}, 0); !errors.Is(err, model.ErrNotLive) {
		t.Fatalf("approving a backtest proposal: %v", err)
	}
	if _, err := svc.Reject(context.Background(), proposalID, 0); !errors.Is(err, model.ErrNotLive) {
		t.Fatalf("rejecting a backtest proposal: %v", err)
	}
	if _, ok := keywords.items[key(scrapermodel.SourceThreads, "bão yagi")]; ok || proposals.decided != 0 {
		t.Fatalf("a backtest proposal changed live state: keywords=%v decided=%d", keywords.items, proposals.decided)
	}
}

func TestApproveReactivatesArchivedOrDisabledKeyword(t *testing.T) {
	svc, _, keywords := newService(t)
	past := time.Date(2026, 11, 14, 0, 0, 0, 0, time.UTC)
	keywords.items[key(scrapermodel.SourceTikTok, "bão yagi")] = scrapermodel.ScraperKeyword{
		ID: "existing-tiktok", Source: scrapermodel.SourceTikTok, Query: "bão yagi",
		IsActive: false, ArchivedAt: &past, DisabledAt: &past, DisabledReason: scrapermodel.KeywordStopTTL,
		EmptyCrawls: 4, ItemsIntoTopic: 12,
	}
	decided, err := svc.Approve(context.Background(), proposalID, []scrapermodel.Source{scrapermodel.SourceTikTok}, 0)
	if err != nil {
		t.Fatalf("approve: %v", err)
	}
	if len(decided.Keywords) != 1 || decided.Keywords[0].Created || !decided.Keywords[0].Reactivated {
		t.Fatalf("linked = %+v, want reactivated=true", decided.Keywords)
	}
	got := keywords.items[key(scrapermodel.SourceTikTok, "bão yagi")]
	if !got.IsActive || got.ArchivedAt != nil || got.DisabledAt != nil || got.DisabledReason != "" || got.EmptyCrawls != 0 || got.ActivatedAt == nil || got.ItemsIntoTopic != 12 {
		t.Fatalf("reactivated keyword = %+v", got)
	}
}

func TestRestoreExpiredProposalAndIdempotentReplay(t *testing.T) {
	svc, proposals, _ := newService(t)
	expiredAt := time.Date(2026, 11, 14, 12, 0, 0, 0, time.UTC)
	item := proposals.items[proposalID]
	item.Status = model.StatusExpired
	item.DecidedAt = &expiredAt
	item.ExpiredReason = model.ExpiredTTL
	item.Revision = 1
	proposals.items[proposalID] = item

	restored, err := svc.Restore(context.Background(), proposalID, 1)
	if err != nil {
		t.Fatalf("restore: %v", err)
	}
	if restored.Status != model.StatusPending || restored.Revision != 2 || restored.RestoredAt == nil || restored.ExpiredReason != "" {
		t.Fatalf("restored = %+v", restored)
	}
	replay, err := svc.Restore(context.Background(), proposalID, 1)
	if err != nil || replay.Status != model.StatusPending || replay.Revision != 2 {
		t.Fatalf("replay = %+v, err = %v", replay, err)
	}
	if _, err := svc.Restore(context.Background(), proposalID, 2); !errors.Is(err, model.ErrDecisionConflict) {
		t.Fatalf("restoring pending proposal = %v, want conflict", err)
	}
}
