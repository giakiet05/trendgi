package proposalmongo

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/proposal/model"
	scrapermodel "github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"go.mongodb.org/mongo-driver/v2/bson"
)

func TestActivityReadsTopicsCrawlsAndHits(t *testing.T) {
	_, database := newRepository(t)
	ctx := context.Background()
	activity, err := NewActivity(database)
	if err != nil {
		t.Fatal(err)
	}
	seen := time.Date(2026, 11, 30, 6, 0, 0, 0, time.UTC)
	insert := func(collection string, documents ...any) {
		t.Helper()
		if _, err := database.Collection(collection).InsertMany(ctx, documents); err != nil {
			t.Fatal(err)
		}
	}
	insert(topicsCollection, bson.M{"_id": "t1", "namespace": nil, "last_seen_at": seen},
		bson.M{"_id": "t2", "namespace": "bt-series", "last_seen_at": seen})
	lastSeen, err := activity.TopicsLastSeen(ctx, []string{"t1", "t2"})
	if err != nil || len(lastSeen) != 1 || !lastSeen["t1"].Equal(seen) {
		t.Fatalf("last seen = %v, err = %v", lastSeen, err)
	}

	live, backtest := seen.Add(-time.Hour), seen.Add(time.Hour)
	insert(pipelineRunsCollection,
		bson.M{"_id": "live", "status": "COMPLETED", "started_at": live, "parameters": bson.M{"topic_namespace": nil}},
		bson.M{"_id": "series", "status": "COMPLETED", "started_at": backtest, "parameters": bson.M{"topic_namespace": "bt"}},
		bson.M{"_id": "ingest-only", "status": "COMPLETED", "started_at": backtest, "parameters": nil})
	processed, err := activity.ProcessedUntil(ctx)
	if err != nil || processed == nil || !processed.Equal(live) {
		t.Fatalf("processed until = %v, err = %v", processed, err)
	}

	started, finished := seen.Add(-3*time.Hour), seen.Add(-2*time.Hour)
	insert(scraperRunsCollection,
		bson.M{"_id": "crawl", "source": "tiktok", "status": "COMPLETED", "started_at": started, "finished_at": finished,
			"input": bson.M{"targets": bson.A{bson.M{"kind": "KEYWORD", "query": "ecco"}, bson.M{"kind": "SEED", "target_key": "c1"}}}},
		bson.M{"_id": "failed", "source": "tiktok", "status": "FAILED", "started_at": started, "finished_at": finished})
	crawls, err := activity.FinishedCrawls(ctx, scrapermodel.SourceTikTok, time.Time{}, seen)
	if err != nil || len(crawls) != 1 || !crawls[0].Queries["ecco"] || len(crawls[0].Queries) != 1 {
		t.Fatalf("crawls = %+v, err = %v", crawls, err)
	}

	inside := started.Add(30 * time.Minute).Format("2006-01-02T15:04:05.000000Z")
	insert(observationsCollection,
		bson.M{"_id": "o1", "content_item_id": "i1", "source": "tiktok", "discovery": bson.M{"query": "ecco"}, "collected_at": inside},
		bson.M{"_id": "o2", "content_item_id": "i2", "source": "tiktok", "discovery": bson.M{"query": "ecco"}, "collected_at": started.Add(10 * time.Minute)},
		bson.M{"_id": "o3", "content_item_id": "i3", "source": "tiktok", "discovery": bson.M{"query": "ecco"}, "collected_at": seen},
		bson.M{"_id": "o4", "content_item_id": "i4", "source": "tiktok", "discovery": bson.M{"query": "other"}, "collected_at": inside})
	// i2 has two documents in the topic and counts once; i5 belongs to it only in a backtest series.
	insert(observationsCollection, bson.M{"_id": "o5", "content_item_id": "i5", "source": "tiktok", "discovery": bson.M{"query": "ecco"}, "collected_at": inside})
	insert(assignmentsCollection,
		bson.M{"_id": "live:d1", "namespace": nil, "topic_id": "t1", "content_item_id": "i1"}, bson.M{"_id": "live:d2", "namespace": nil, "topic_id": "t1", "content_item_id": "i2"},
		bson.M{"_id": "live:d2b", "namespace": nil, "topic_id": "t1", "content_item_id": "i2"}, bson.M{"_id": "live:d3", "namespace": nil, "topic_id": "t1", "content_item_id": "i3"},
		bson.M{"_id": "live:d4", "namespace": nil, "topic_id": "t1", "content_item_id": "i4"}, bson.M{"_id": "bt:d5", "namespace": "bt", "topic_id": "t1", "content_item_id": "i5"})
	hits, err := activity.TopicHits(ctx, scrapermodel.SourceTikTok, "ecco", crawls[0], "t1")
	if err != nil || hits != 2 {
		t.Fatalf("hits = %d, err = %v", hits, err)
	}
}

func TestPolicyStoreSeedsAndReplaces(t *testing.T) {
	_, database := newRepository(t)
	ctx := context.Background()
	store, err := NewPolicyStore(database)
	if err != nil {
		t.Fatal(err)
	}
	now := time.Date(2026, 11, 30, 6, 0, 0, 0, time.UTC)
	policy, err := store.Current(ctx, now)
	if err != nil || policy.Revision != 0 || policy.KeywordTTLHours != 24 || policy.Action != model.ActionArchive {
		t.Fatalf("seeded = %+v, err = %v", policy, err)
	}
	policy.KeywordTTLHours = 48
	stored, err := store.Replace(ctx, 0, policy, now)
	if err != nil || stored.Revision != 1 {
		t.Fatalf("stored = %+v, err = %v", stored, err)
	}
	if _, err := store.Replace(ctx, 0, policy, now); !errors.Is(err, model.ErrPolicyConflict) {
		t.Fatalf("stale replace = %v", err)
	}
	again, err := store.Current(ctx, now)
	if err != nil || again.KeywordTTLHours != 48 || again.Revision != 1 {
		t.Fatalf("current = %+v, err = %v", again, err)
	}
	// Legacy ADR-0033 document with keyword_ttl_days, delete_after_days and DISABLE migrates cleanly on read.
	if _, err := database.Collection(PolicyCollection).ReplaceOne(ctx, bson.M{"_id": model.PolicyID}, bson.M{
		"_id": model.PolicyID, "proposal_ttl_hours": 24, "expire_proposals_when_topic_inactive": true,
		"keyword_ttl_days": 5, "keyword_after_topic_inactive_hours": 24, "keyword_max_empty_crawls": 4,
		"action": "DISABLE", "delete_after_days": 10, "max_keywords_per_topic": 3, "max_topic_keywords": 30,
		"sweep_enabled": true, "revision": int64(2), "updated_at": now,
	}); err != nil {
		t.Fatal(err)
	}
	migrated, err := store.Current(ctx, now)
	if err != nil || migrated.KeywordTTLHours != 120 || migrated.KeywordArchiveRetentionDays != 10 || migrated.Action != model.ActionArchive {
		t.Fatalf("migrated = %+v, err = %v", migrated, err)
	}
}

func TestRepositoryExpiresPendingProposal(t *testing.T) {
	repository, database := newRepository(t)
	ctx := context.Background()
	created := time.Date(2026, 11, 29, 6, 0, 0, 0, time.UTC)
	id := "6f1c2c43-5d0e-5b7e-9a51-0e5d4f3b2a10"
	if _, err := database.Collection(Collection).InsertOne(ctx, bson.M{"_id": id, "topic_id": "t1", "query": "ecco",
		"status": "PENDING", "created_at": created, "revision": int64(0)}); err != nil {
		t.Fatal(err)
	}
	pending, err := repository.PendingProposals(ctx)
	if err != nil || len(pending) != 1 {
		t.Fatalf("pending = %v, err = %v", pending, err)
	}
	expired, err := repository.Decide(ctx, id, 0, model.Decision{Status: model.StatusExpired, DecidedAt: created.Add(25 * time.Hour),
		ExpiredReason: model.ExpiredTTL})
	if err != nil || expired.Status != model.StatusExpired || expired.ExpiredReason != model.ExpiredTTL || expired.Revision != 1 {
		t.Fatalf("expired = %+v, err = %v", expired, err)
	}
}
