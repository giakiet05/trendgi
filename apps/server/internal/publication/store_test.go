package publication

import (
	"context"
	"errors"
	"fmt"
	"os"
	"testing"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// testDatabase opens a throwaway database, skipping when MONGODB_TEST_URI is unset (see Makefile test-integration).
func testDatabase(t *testing.T) *mongo.Database {
	t.Helper()
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatalf("connect: %v", err)
	}
	database := client.Database(fmt.Sprintf("publication_test_%d", time.Now().UnixNano()))
	t.Cleanup(func() {
		ctx := context.Background()
		_ = database.Drop(ctx)
		_ = client.Disconnect(ctx)
	})
	return database
}

func TestMongoStore(t *testing.T) {
	ctx := context.Background()
	database := testDatabase(t)
	insert := func(collection string, documents ...any) {
		t.Helper()
		if _, err := database.Collection(collection).InsertMany(ctx, documents); err != nil {
			t.Fatalf("insert %s: %v", collection, err)
		}
	}
	t1 := time.Date(2026, 12, 5, 1, 0, 0, 0, time.UTC)
	t2 := t1.Add(6 * time.Hour)
	insert("topics",
		bson.M{"_id": "live-active", "name": "kw", "created_at": t1, "last_seen_at": t2, "lifecycle_status": "ACTIVE",
			"keywords": bson.A{bson.M{"term": "vàng", "weight": 0.5}}, "sources": bson.M{"news": int32(3)}, "representative_document_ids": bson.A{"doc-1", "doc-2"},
			"analysis":        bson.M{"name": "Giá vàng", "summary": "Tóm tắt", "key_points": bson.A{"Ý chính"}, "scope": "EVENT", "flagged": false, "domain": "ECONOMY"},
			"domain_override": bson.M{"value": "DRAMA"}, "hidden": bson.M{"reason": "SPAM", "at": t1}},
		bson.M{"_id": "live-llm-domain", "name": "bóng đá", "created_at": t1, "last_seen_at": t2, "lifecycle_status": "ACTIVE",
			"analysis": bson.M{"name": "V-League", "scope": "GENERAL", "flagged": false, "domain": "SPORTS"}},
		bson.M{"_id": "live-noise", "name": "bán hàng", "created_at": t1, "last_seen_at": t2, "lifecycle_status": "ACTIVE",
			"analysis": bson.M{"name": "Bán hàng", "scope": "NOISE", "flagged": true, "domain": "LIFESTYLE"}},
		bson.M{"_id": "live-legacy", "name": "cũ", "created_at": t1, "last_seen_at": t2, "lifecycle_status": "ACTIVE",
			"analysis": bson.M{"name": "Topic cũ", "scope": "EVENT", "flagged": false}},
		bson.M{"_id": "live-archived-with-trend", "name": "old", "created_at": t1, "last_seen_at": t1, "lifecycle_status": "ARCHIVED",
			"absorbed_into": bson.M{"topic_id": "live-active", "run_id": "run-2", "share": 0.8}},
		bson.M{"_id": "live-archived", "name": "gone", "created_at": t1, "last_seen_at": t1, "lifecycle_status": "ARCHIVED"},
		bson.M{"_id": "series-topic", "name": "series", "created_at": t1, "last_seen_at": t2, "namespace": "bt-1"},
	)
	insert("trends",
		bson.M{"_id": "trend-1", "topic_id": "live-archived-with-trend", "status": "ENDED", "created_at": t1, "updated_at": t2,
			"label": bson.M{"value": "FALSE_ALARM"}, "analysis": bson.M{"development": "Diễn biến", "risk": "HIGH", "key_events": bson.A{"A"}}},
		bson.M{"_id": "trend-series", "topic_id": "series-topic", "status": "RISING", "created_at": t1, "updated_at": t2, "namespace": "bt-1"},
	)
	insert("topic_observations",
		bson.M{"_id": "o1", "topic_id": "live-active", "observed_at": t1, "items": int64(10)},
		bson.M{"_id": "o2", "topic_id": "live-active", "observed_at": t2, "items": int64(25)},
		bson.M{"_id": "o0", "topic_id": "live-active", "observed_at": t1.Add(-6 * time.Hour), "items": int64(3)},
	)
	insert("item_documents",
		bson.M{"_id": "doc-1", "content_item_id": "item-1", "source": "news", "collected_at": "2026-12-05T02:00:00Z"},
		bson.M{"_id": "doc-2", "content_item_id": "item-2", "source": "tiktok", "collected_at": "2026-12-04T17:30:00+00:00"},
		bson.M{"_id": "doc-3", "content_item_id": "item-3", "source": "news", "collected_at": "2026-12-04T10:00:00Z"},
	)
	insert("item_observations",
		bson.M{"_id": "obs-1a", "content_item_id": "item-1", "source": "news", "url": "https://vnexpress.net/a", "collected_at": "2026-12-05T02:00:00Z",
			"content": bson.M{"title": "Bản cũ"}, "author": bson.M{"display_name": "VnExpress", "followers": nil}},
		bson.M{"_id": "obs-1b", "content_item_id": "item-1", "source": "news", "url": "https://vnexpress.net/a", "collected_at": "2026-12-05T03:00:00Z",
			"content": bson.M{"title": "Bản mới"}, "metrics": bson.M{"likes": int64(4), "comments": int64(1)}},
		bson.M{"_id": "obs-2", "content_item_id": "item-2", "source": "tiktok", "url": "https://tiktok.com/v", "collected_at": "2026-12-04T16:30:00Z",
			"author": bson.M{"display_name": "Kênh", "followers": int64(200_000)}},
	)
	store, err := NewMongoStore(database)
	if err != nil {
		t.Fatal(err)
	}
	if err := EnsureIndexes(ctx, database); err != nil {
		t.Fatalf("indexes: %v", err)
	}

	rules, err := store.Rules(ctx)
	if err != nil || rules != DefaultRules() {
		t.Fatalf("default rules = %+v, %v", rules, err)
	}
	saved := Rules{HighRisk: HighRiskHide, ChannelNameMinFollowers: 7, UpdatedAt: t2}
	if err := store.SaveRules(ctx, saved); err != nil {
		t.Fatal(err)
	}
	if rules, err = store.Rules(ctx); err != nil || rules.ChannelNameMinFollowers != 7 || rules.HighRisk != HighRiskHide || !rules.UpdatedAt.Equal(t2) {
		t.Fatalf("saved rules = %+v, %v", rules, err)
	}

	topics, err := store.Topics(ctx)
	if err != nil || len(topics) != 5 {
		t.Fatalf("topics = %+v, %v (want the four live topics and the archived one with a trend)", topics, err)
	}
	byID := map[string]TopicRecord{}
	for _, topic := range topics {
		byID[topic.ID] = topic
	}
	active := byID["live-active"]
	if active.DisplayName() != "Giá vàng" || active.Domain == nil || *active.Domain != "DRAMA" || !active.Hidden || active.Category() != "EVENT" {
		t.Fatalf("active topic = %+v", active)
	}
	if sports := byID["live-llm-domain"]; sports.Domain == nil || *sports.Domain != "SPORTS" {
		t.Fatalf("LLM domain = %+v", sports)
	}
	if noise := byID["live-noise"]; noise.Domain != nil || noise.Category() != "NOISE" {
		t.Fatalf("a NOISE topic must carry no domain: %+v", noise)
	}
	if legacy := byID["live-legacy"]; legacy.Domain != nil || legacy.Category() != "EVENT" {
		t.Fatalf("a topic analyzed before v9 stays unclassified: %+v", legacy)
	}
	if archived := byID["live-archived-with-trend"]; archived.AbsorbedInto == nil || *archived.AbsorbedInto != "live-active" {
		t.Fatalf("absorbed topic = %+v", archived)
	}

	trends, err := store.Trends(ctx, []string{"live-archived-with-trend", "series-topic"})
	if err != nil || len(trends) != 1 || !trends[0].FalseAlarm || trends[0].Usable() || *trends[0].Development != "Diễn biến" {
		t.Fatalf("trends = %+v, %v", trends, err)
	}

	evals, err := store.Evaluations(ctx, []string{"live-active"})
	if err != nil || !evals.At.Equal(t2) || evals.PreviousAt == nil || !evals.PreviousAt.Equal(t1) || evals.Current["live-active"] != 25 || evals.Previous["live-active"] != 10 {
		t.Fatalf("evaluations = %+v, %v", evals, err)
	}
	volume, err := store.Volume(ctx, "live-active", t1)
	if err != nil || len(volume) != 2 || volume[1].Items != 25 {
		t.Fatalf("volume = %+v, %v", volume, err)
	}

	evidence, err := store.Evidence(ctx, []string{"doc-2", "doc-1", "doc-missing"}, 5)
	if err != nil || len(evidence) != 2 || evidence[0].Source != "tiktok" || *evidence[0].Followers != 200_000 {
		t.Fatalf("evidence = %+v, %v", evidence, err)
	}
	if *evidence[1].Title != "Bản mới" || *evidence[1].Likes != 4 {
		t.Fatalf("evidence must use the latest observation: %+v", evidence[1])
	}

	day := time.Date(2026, 12, 5, 0, 0, 0, 0, vietnam)
	counts, err := store.SourceCountsBetween(ctx, day, day.AddDate(0, 0, 1))
	if err != nil || counts["news"] != 1 || counts["tiktok"] != 1 {
		t.Fatalf("counts = %+v, %v (doc-3 is the previous Vietnam day)", counts, err)
	}

	next := Publication{Mode: ModeApproved, Pinned: true, By: "kiet@example.com", At: t2}
	if err := store.SetPublication(ctx, "live-active", next, actionApprove, nil); err != nil {
		t.Fatal(err)
	}
	// The processor updates topics field by field with $set; the admin decision must survive.
	if _, err := database.Collection("topics").UpdateOne(ctx, bson.M{"_id": "live-active"},
		bson.M{"$set": bson.M{"last_seen_at": t2.Add(time.Hour), "size": 99, "analysis": bson.M{"name": "Giá vàng tăng", "scope": "EVENT"}}}); err != nil {
		t.Fatal(err)
	}
	topics, err = store.Topics(ctx)
	if err != nil {
		t.Fatal(err)
	}
	for _, topic := range topics {
		if topic.ID == "live-active" && (topic.Publication == nil || topic.Publication.Mode != ModeApproved || !topic.Publication.Pinned) {
			t.Fatalf("publication lost after processor update: %+v", topic.Publication)
		}
	}
	var action bson.M
	if err := database.Collection("manual_actions").FindOne(ctx, bson.M{"subject_id": "live-active"}).Decode(&action); err != nil {
		t.Fatalf("manual action: %v", err)
	}
	if action["action"] != actionApprove || action["subject"] != "topic" {
		t.Fatalf("manual action = %+v", action)
	}
	if err := store.SetPublication(ctx, "series-topic", next, actionApprove, nil); !errors.Is(err, ErrTopicNotFound) {
		t.Fatalf("backtest topics must not be publishable: %v", err)
	}
}
