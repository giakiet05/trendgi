package service

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/proposal/model"
	scrapermodel "github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// capKeyword builds an active TOPIC keyword of topic-1 live since the given hour offset.
func capKeyword(id, topicID, query string, hoursAgo int) scrapermodel.ScraperKeyword {
	keyword := topicKeyword(id, topicID, sweepNow.Add(-time.Duration(hoursAgo)*time.Hour))
	keyword.Query = query
	return keyword
}

func TestApproveReplacesOldestTopicQueryAtPerTopicCap(t *testing.T) {
	svc, _, _ := newService(t)
	lifecycle := &fakeLifecycle{saved: map[string]scrapermodel.ScraperKeyword{}, items: []scrapermodel.ScraperKeyword{
		capKeyword("old-threads", "topic-1", "bão số 3", 30), capKeyword("old-tiktok", "topic-1", "bão số 3", 30),
		capKeyword("mid", "topic-1", "lũ quét", 20), capKeyword("new", "topic-1", "sạt lở", 10),
		capKeyword("other", "topic-2", "iphone duo", 50),
	}}
	svc.WithCaps(&fakePolicies{policy: model.DefaultPolicy()}, lifecycle)

	if _, err := svc.Approve(context.Background(), proposalID, []scrapermodel.Source{scrapermodel.SourceThreads}, 0); err != nil {
		t.Fatal(err)
	}
	if len(lifecycle.saved) != 2 {
		t.Fatalf("saved = %v", lifecycle.saved)
	}
	for _, id := range []string{"old-threads", "old-tiktok"} {
		if saved := lifecycle.saved[id]; saved.IsActive || saved.DisabledReason != scrapermodel.KeywordStopReplaced {
			t.Errorf("%s = %+v, want replaced", id, saved)
		}
	}
}

func TestApproveRefusesBeyondSystemCap(t *testing.T) {
	svc, proposals, _ := newService(t)
	lifecycle := &fakeLifecycle{saved: map[string]scrapermodel.ScraperKeyword{}, items: []scrapermodel.ScraperKeyword{
		capKeyword("a", "topic-2", "a", 1), capKeyword("b", "topic-3", "b", 1),
	}}
	policy := model.DefaultPolicy()
	policy.MaxTopicKeywords, policy.MaxKeywordsPerTopic = 2, 2
	svc.WithCaps(&fakePolicies{policy: policy}, lifecycle)

	_, err := svc.Approve(context.Background(), proposalID, []scrapermodel.Source{scrapermodel.SourceThreads}, 0)
	if !errors.Is(err, model.ErrKeywordCapReached) {
		t.Fatalf("err = %v", err)
	}
	if proposals.items[proposalID].Status != model.StatusPending || len(lifecycle.saved) != 0 {
		t.Fatal("a refused approval must change nothing")
	}
}

func TestApproveOfARunningQueryIgnoresCaps(t *testing.T) {
	svc, _, _ := newService(t)
	lifecycle := &fakeLifecycle{saved: map[string]scrapermodel.ScraperKeyword{}, items: []scrapermodel.ScraperKeyword{
		capKeyword("same", "topic-9", "bão yagi", 1),
	}}
	policy := model.DefaultPolicy()
	policy.MaxTopicKeywords, policy.MaxKeywordsPerTopic = 1, 1
	svc.WithCaps(&fakePolicies{policy: policy}, lifecycle)
	if _, err := svc.Approve(context.Background(), proposalID, []scrapermodel.Source{scrapermodel.SourceThreads}, 0); err != nil {
		t.Fatalf("linking a running query must pass: %v", err)
	}
}

func TestApproveReplacingUsesAdminChoiceAtPerTopicCap(t *testing.T) {
	svc, _, _ := newService(t)
	lifecycle := &fakeLifecycle{saved: map[string]scrapermodel.ScraperKeyword{}, items: []scrapermodel.ScraperKeyword{
		capKeyword("old", "topic-1", "bão số 3", 30), capKeyword("mid", "topic-1", "lũ quét", 20), capKeyword("new", "topic-1", "sạt lở", 10),
	}}
	svc.WithCaps(&fakePolicies{policy: model.DefaultPolicy()}, lifecycle)

	if _, err := svc.ApproveReplacing(context.Background(), proposalID, []scrapermodel.Source{scrapermodel.SourceThreads}, 0, []string{"sạt lở"}); err != nil {
		t.Fatal(err)
	}
	if len(lifecycle.saved) != 1 || lifecycle.saved["new"].IsActive || lifecycle.saved["new"].DisabledReason != scrapermodel.KeywordStopReplaced {
		t.Fatalf("saved = %v, want only the chosen query replaced", lifecycle.saved)
	}
}

func TestApproveReplacingFillsWithOldestWhenChoiceIsNotEnough(t *testing.T) {
	svc, _, _ := newService(t)
	lifecycle := &fakeLifecycle{saved: map[string]scrapermodel.ScraperKeyword{}, items: []scrapermodel.ScraperKeyword{
		capKeyword("old", "topic-1", "bão số 3", 30), capKeyword("mid", "topic-1", "lũ quét", 20), capKeyword("new", "topic-1", "sạt lở", 10),
	}}
	policy := model.DefaultPolicy()
	policy.MaxKeywordsPerTopic = 2
	svc.WithCaps(&fakePolicies{policy: policy}, lifecycle)

	if _, err := svc.ApproveReplacing(context.Background(), proposalID, []scrapermodel.Source{scrapermodel.SourceThreads}, 0, []string{"sạt lở"}); err != nil {
		t.Fatal(err)
	}
	if len(lifecycle.saved) != 2 || lifecycle.saved["new"].IsActive || lifecycle.saved["old"].IsActive {
		t.Fatalf("saved = %v, want the chosen and the oldest query replaced", lifecycle.saved)
	}
}

func TestApproveReplacingRejectsQueryOfAnotherTopic(t *testing.T) {
	svc, proposals, _ := newService(t)
	lifecycle := &fakeLifecycle{saved: map[string]scrapermodel.ScraperKeyword{}, items: []scrapermodel.ScraperKeyword{
		capKeyword("own", "topic-1", "bão số 3", 30), capKeyword("other", "topic-2", "iphone duo", 5),
	}}
	svc.WithCaps(&fakePolicies{policy: model.DefaultPolicy()}, lifecycle)

	_, err := svc.ApproveReplacing(context.Background(), proposalID, []scrapermodel.Source{scrapermodel.SourceThreads}, 0, []string{"iphone duo"})
	var validation *model.ValidationError
	if !errors.As(err, &validation) {
		t.Fatalf("err = %v, want a replace_queries validation error", err)
	}
	if proposals.items[proposalID].Status != model.StatusPending || len(lifecycle.saved) != 0 {
		t.Fatal("a refused approval must change nothing")
	}
}
