package service

import (
	"context"
	"io"
	"log/slog"
	"sync"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/events"
	"github.com/giakiet05/thesis/apps/server/internal/proposal/model"
	scrapermodel "github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/google/uuid"
)

type fakeAutoPolicyStore struct {
	policy model.Policy
}

func (f *fakeAutoPolicyStore) Current(context.Context, time.Time) (model.Policy, error) {
	return f.policy, nil
}
func (f *fakeAutoPolicyStore) Replace(_ context.Context, expected int64, policy model.Policy, now time.Time) (model.Policy, error) {
	policy.Revision = expected + 1
	policy.UpdatedAt = now
	f.policy = policy
	return policy, nil
}

type fakeAutoRepo struct {
	mu    sync.Mutex
	items map[string]model.KeywordProposal
}

func newFakeAutoRepo(list ...model.KeywordProposal) *fakeAutoRepo {
	m := make(map[string]model.KeywordProposal, len(list))
	for _, p := range list {
		m[p.ID] = p
	}
	return &fakeAutoRepo{items: m}
}

func (f *fakeAutoRepo) List(context.Context, model.ListOptions) (model.Page, error) {
	return model.Page{}, nil
}

func (f *fakeAutoRepo) FindByID(_ context.Context, id string) (model.KeywordProposal, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	p, ok := f.items[id]
	if !ok {
		return model.KeywordProposal{}, model.ErrProposalNotFound
	}
	return p, nil
}

func (f *fakeAutoRepo) Decide(_ context.Context, id string, expected int64, d model.Decision) (model.KeywordProposal, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	p, ok := f.items[id]
	if !ok {
		return model.KeywordProposal{}, model.ErrProposalNotFound
	}
	if p.Revision != expected || p.Status != model.StatusPending {
		return p, model.ErrDecisionConflict
	}
	p.Status = d.Status
	at := d.DecidedAt
	p.DecidedAt = &at
	p.DecidedBy = d.DecidedBy
	p.Keywords = d.Keywords
	p.Revision++
	f.items[id] = p
	return p, nil
}

func (f *fakeAutoRepo) Restore(context.Context, string, int64, time.Time) (model.KeywordProposal, error) {
	return model.KeywordProposal{}, nil
}

func (f *fakeAutoRepo) PendingProposals(context.Context) ([]model.KeywordProposal, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	out := make([]model.KeywordProposal, 0)
	for _, p := range f.items {
		if p.Status == model.StatusPending && p.IsLive() {
			out = append(out, p)
		}
	}
	return out, nil
}

type fakeAutoKeywords struct {
	mu    sync.Mutex
	items map[string]scrapermodel.ScraperKeyword
}

func newFakeAutoKeywords() *fakeAutoKeywords {
	return &fakeAutoKeywords{items: map[string]scrapermodel.ScraperKeyword{}}
}

func (f *fakeAutoKeywords) Create(_ context.Context, kw scrapermodel.ScraperKeyword) (scrapermodel.ScraperKeyword, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	key := string(kw.Source) + "|" + kw.Query
	if _, exists := f.items[key]; exists {
		return scrapermodel.ScraperKeyword{}, scrapermodel.ErrDuplicateKeyword
	}
	f.items[key] = kw
	return kw, nil
}

func (f *fakeAutoKeywords) FindByQuery(_ context.Context, source scrapermodel.Source, query string) (scrapermodel.ScraperKeyword, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	kw, ok := f.items[string(source)+"|"+query]
	if !ok {
		return scrapermodel.ScraperKeyword{}, scrapermodel.ErrKeywordNotFound
	}
	return kw, nil
}

func (f *fakeAutoKeywords) SaveLifecycle(_ context.Context, kw scrapermodel.ScraperKeyword) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.items[string(kw.Source)+"|"+kw.Query] = kw
	return nil
}

func (f *fakeAutoKeywords) FindAll(context.Context) ([]scrapermodel.ScraperKeyword, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	out := make([]scrapermodel.ScraperKeyword, 0, len(f.items))
	for _, kw := range f.items {
		out = append(out, kw)
	}
	return out, nil
}

func (f *fakeAutoKeywords) Delete(context.Context, string) error { return nil }

type fakeLiveChecker map[string]bool

func (f fakeLiveChecker) IsLivePipelineRun(_ context.Context, runID string) (bool, error) {
	return f[runID], nil
}

type captureNotifier struct {
	mu      sync.Mutex
	calls   int
	runID   string
	records []AutoApprovedRecord
	remain  int64
}

func (c *captureNotifier) NotifyAutoApprove(_ context.Context, runID string, approved []AutoApprovedRecord, pendingRemain int64, _ time.Time) {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.calls++
	c.runID = runID
	c.records = append([]AutoApprovedRecord(nil), approved...)
	c.remain = pendingRemain
}

func makeScoredProposal(query, topicID, topicName, decision string, score *int, ns *string, createdAt time.Time) model.KeywordProposal {
	id, _ := uuid.NewV7()
	var rev *model.Review
	if decision != "" {
		rev = &model.Review{Status: "OK", Decision: decision, Score: score, Reason: "Specific event term", Model: "gpt-6-luna"}
	}
	return model.KeywordProposal{
		ID:        id.String(),
		TopicID:   topicID,
		TopicName: topicName,
		Query:     query,
		Status:    model.StatusPending,
		Coherence: "COHERENT",
		Namespace: ns,
		CreatedAt: createdAt,
		Revision:  0,
		Review:    rev,
	}
}

func intPtr(v int) *int { return &v }

func TestAutoApproverRulesCapsAndNotification(t *testing.T) {
	logger := slog.New(slog.NewTextHandler(io.Discard, nil))
	now := time.Date(2026, 12, 3, 2, 0, 0, 0, time.UTC)
	btSeries := "bt-series-1"

	pHigh := makeScoredProposal("concert ha noi", "tp-1", "Concert HN", "APPROVE", intPtr(92), nil, now.Add(-10*time.Minute))
	pMid := makeScoredProposal("ve concert ha noi", "tp-2", "Ve Concert", "APPROVE", intPtr(84), nil, now.Add(-5*time.Minute))
	pLow := makeScoredProposal("nhac viet", "tp-3", "Nhac Viet", "APPROVE", intPtr(72), nil, now.Add(-4*time.Minute))
	pReject := makeScoredProposal("tin nong", "tp-4", "Tin Nong", "REJECT", intPtr(95), nil, now.Add(-3*time.Minute))
	pUnrev := makeScoredProposal("unreviewed", "tp-5", "Topic 5", "", nil, nil, now.Add(-2*time.Minute))
	pBacktest := makeScoredProposal("bt query", "tp-bt", "BT Topic", "APPROVE", intPtr(99), &btSeries, now.Add(-1*time.Minute))

	repo := newFakeAutoRepo(pHigh, pMid, pLow, pReject, pUnrev, pBacktest)
	kws := newFakeAutoKeywords()
	policy := model.DefaultPolicy()
	policy.AutoApprove = false
	policy.AutoApproveMinScore = 80
	policy.AutoApproveSources = []scrapermodel.Source{scrapermodel.SourceFacebook, scrapermodel.SourceTikTok}
	policyStore := &fakeAutoPolicyStore{policy: policy}

	svc, err := New(repo, kws, logger)
	if err != nil {
		t.Fatal(err)
	}
	svc.WithCaps(policyStore, kws)
	notifier := &captureNotifier{}
	approver, err := NewAutoApprover(svc, policyStore, repo, fakeLiveChecker{"live-run": true, "bt-run": false}, notifier, logger)
	if err != nil {
		t.Fatal(err)
	}

	// 1. Disabled by default -> no-op.
	out, err := approver.ProcessRun(context.Background(), "live-run")
	if err != nil || out.Approved != 0 || notifier.calls != 0 {
		t.Fatalf("expected disabled auto-approve to be no-op: out=%+v calls=%d err=%v", out, notifier.calls, err)
	}

	// 2. Enable auto-approve; backtest run must be skipped.
	policyStore.policy.AutoApprove = true
	out, err = approver.ProcessRun(context.Background(), "bt-run")
	if err != nil || out.Approved != 0 || notifier.calls != 0 {
		t.Fatalf("expected backtest run to be skipped: out=%+v calls=%d err=%v", out, notifier.calls, err)
	}

	// 3. Live run approves pHigh (92) and pMid (84) only, leaves others PENDING, never touches backtest, sends 1 grouped notification.
	out, err = approver.ProcessRun(context.Background(), "live-run")
	if err != nil {
		t.Fatal(err)
	}
	if out.Approved != 2 || out.PendingRemain != 3 {
		t.Fatalf("expected 2 approved and 3 remaining live pending, got %+v", out)
	}
	if notifier.calls != 1 || len(notifier.records) != 2 || notifier.records[0].Query != "concert ha noi" || notifier.records[1].Query != "ve concert ha noi" {
		t.Fatalf("unexpected notification payload: calls=%d records=%+v", notifier.calls, notifier.records)
	}
	savedHigh, _ := repo.FindByID(context.Background(), pHigh.ID)
	if savedHigh.Status != model.StatusApproved || savedHigh.DecidedBy != model.DecidedByLLM {
		t.Fatalf("expected pHigh approved by LLM, got %+v", savedHigh)
	}
	savedLow, _ := repo.FindByID(context.Background(), pLow.ID)
	savedBT, _ := repo.FindByID(context.Background(), pBacktest.ID)
	if savedLow.Status != model.StatusPending || savedBT.Status != model.StatusPending {
		t.Fatalf("expected low-score and backtest proposals untouched")
	}
}

func TestAutoApproverStopsAtCapAndRespondsToHubEvent(t *testing.T) {
	logger := slog.New(slog.NewTextHandler(io.Discard, nil))
	now := time.Date(2026, 12, 3, 2, 0, 0, 0, time.UTC)

	p1 := makeScoredProposal("best query", "tp-1", "Topic 1", "APPROVE", intPtr(96), nil, now)
	p2 := makeScoredProposal("second query", "tp-2", "Topic 2", "APPROVE", intPtr(88), nil, now.Add(time.Minute))
	repo := newFakeAutoRepo(p1, p2)
	kws := newFakeAutoKeywords()
	policy := model.DefaultPolicy()
	policy.AutoApprove = true
	policy.AutoApproveMinScore = 80
	policy.AutoApproveSources = []scrapermodel.Source{scrapermodel.SourceFacebook}
	policy.MaxKeywordsPerTopic = 1
	policy.MaxTopicKeywords = 1
	policyStore := &fakeAutoPolicyStore{policy: policy}

	svc, _ := New(repo, kws, logger)
	svc.WithCaps(policyStore, kws)
	notifier := &captureNotifier{}
	approver, _ := NewAutoApprover(svc, policyStore, repo, fakeLiveChecker{"run-cap": true}, notifier, logger)

	hub := events.NewHub(logger)
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() {
		defer close(done)
		approver.RunEventLoop(ctx, hub)
	}()

	// Wait briefly for subscription, then publish completed pipeline event.
	deadline := time.Now().Add(time.Second)
	for hub.Subscribers() == 0 && time.Now().Before(deadline) {
		time.Sleep(5 * time.Millisecond)
	}
	hub.Publish(events.Event{Type: events.TypePipelineRun, ID: "run-cap", Status: "COMPLETED"})

	deadline = time.Now().Add(2 * time.Second)
	for time.Now().Before(deadline) {
		notifier.mu.Lock()
		calls := notifier.calls
		notifier.mu.Unlock()
		if calls > 0 {
			break
		}
		time.Sleep(10 * time.Millisecond)
	}
	cancel()
	<-done

	if notifier.calls != 1 || len(notifier.records) != 1 || notifier.records[0].Query != "best query" {
		t.Fatalf("expected only highest-scoring proposal approved before hitting cap=1: calls=%d records=%+v", notifier.calls, notifier.records)
	}
	saved2, _ := repo.FindByID(context.Background(), p2.ID)
	if saved2.Status != model.StatusPending {
		t.Fatalf("expected second proposal to remain PENDING after cap reached")
	}
}
