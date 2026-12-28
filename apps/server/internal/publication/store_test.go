package publication

import (
	"context"
	"errors"
	"fmt"
	"os"
	"slices"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/ranking"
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
		bson.M{"_id": "live-active", "namespace": nil, "name": "Giá vàng", "subject": "vàng", "matter": "giá vàng trong nước", "domain": "ECONOMY", "created_at": t1, "last_seen_at": t2, "lifecycle_status": "ACTIVE",
			"sources": bson.M{"news": int32(3)}, "representative_document_ids": bson.A{"doc-1"}, "anchor_document_ids": bson.A{"doc-2"},
			"analysis": bson.M{"summary": "Tóm tắt", "development": "Diễn biến", "entities": bson.A{"SJC"}, "risk": "HIGH", "risk_reason": "Tin chưa kiểm chứng", "sentiment": "NEUTRAL",
				"marketing": bson.M{"stance": "RIDE", "rationale": "Vì", "actions": bson.A{"Làm"}}, "social_management": bson.M{"stance": "WATCH", "actions": nil},
				"selected_posts": bson.A{bson.M{"document_id": "doc-2", "source": "tiktok", "display_title": "Tiêu đề"}}},
			"events":   bson.A{bson.M{"date": "2026-12-05", "text": "Lập đỉnh", "major": true, "first_seen_at": t1}, bson.M{"text": " "}},
			"dynamics": bson.M{"posts": int32(9), "window_hours": int32(6), "first_post_at": t1, "windows": bson.A{bson.M{"start": t1, "posts": int32(9)}}, "top_channels": bson.A{"secret"}},
			"facets": bson.A{
				bson.M{"id": "f-small", "name": "Vàng nhẫn", "description": "d", "summary": "Nhẫn tăng.", "size": int32(12), "share": 0.2, "new_24h": int32(2), "representative_document_ids": bson.A{"doc-1"}},
				bson.M{"id": "f-new", "name": "Vàng miếng", "description": "d", "summary": nil, "size": int32(4), "share": 0.1, "new_24h": int32(4), "representative_document_ids": bson.A{}},
				bson.M{"id": "f-large", "name": "Vàng thế giới", "description": "d", "summary": "Lập đỉnh.", "size": int32(40), "share": 0.7, "new_24h": int32(9), "representative_document_ids": bson.A{"doc-2"}}},
			"domain_override": bson.M{"value": "DRAMA"}, "hidden": bson.M{"reason": "SPAM", "at": t1}},
		bson.M{"_id": "live-plain", "namespace": nil, "name": "Bài đầu tiên", "created_at": t1, "last_seen_at": t2, "lifecycle_status": "ACTIVE", "domain": "SPORTS", "hidden": nil},
		bson.M{"_id": "live-archived-with-trend", "name": "old", "created_at": t1, "last_seen_at": t1, "lifecycle_status": "ARCHIVED", "archived_model": true,
			"absorbed_into": bson.M{"topic_id": "live-active", "run_id": "run-2", "share": 0.8}},
		bson.M{"_id": "live-archived", "name": "gone", "created_at": t1, "last_seen_at": t1, "lifecycle_status": "ARCHIVED"},
		bson.M{"_id": "series-topic", "name": "series", "created_at": t1, "last_seen_at": t2, "namespace": "bt-1"},
	)
	insert("trends",
		bson.M{"_id": "trend-1", "topic_id": "live-archived-with-trend", "status": "ENDED", "started_at": t1, "updated_at": t2, "ended_at": t2,
			"peak_posts": int32(70), "label": bson.M{"value": "FALSE_ALARM"}},
		bson.M{"_id": "trend-0", "topic_id": "live-active", "status": "ENDED", "started_at": t1.Add(-time.Hour), "updated_at": t2, "ended_at": t1},
		bson.M{"_id": "trend-2", "topic_id": "live-active", "status": "RISING", "started_at": t2, "updated_at": t2, "ended_at": nil},
		bson.M{"_id": "trend-series", "topic_id": "series-topic", "status": "RISING", "started_at": t1, "updated_at": t2, "namespace": "bt-1"},
	)
	insert("topic_observations",
		bson.M{"_id": "o1", "topic_id": "live-active", "observed_at": t1, "posts_24h": int64(10), "posts": int64(12), "interactions": nil, "trend_status": nil},
		bson.M{"_id": "o2", "topic_id": "live-active", "observed_at": t2, "posts_24h": int64(25), "posts": int64(40), "interactions": int64(700), "trend_status": "RISING"},
		bson.M{"_id": "o0", "topic_id": "live-active", "observed_at": t1.Add(-6 * time.Hour), "posts_24h": int64(3), "trend_status": "ENDED"},
		// A row written by the previous pipeline has no 24-hour count and must not become an evaluation.
		bson.M{"_id": "old", "topic_id": "live-active", "observed_at": t2.Add(time.Hour), "items": int64(99)},
	)
	insert("topic_assignments",
		bson.M{"_id": "live:doc-1", "namespace": nil, "topic_id": "live-active", "source": "news", "published_at": time.Date(2026, 12, 4, 18, 0, 0, 0, time.UTC)},
		bson.M{"_id": "live:doc-2", "namespace": nil, "topic_id": "live-active", "source": "tiktok", "published_at": t1},
		bson.M{"_id": "live:doc-3", "namespace": nil, "topic_id": "live-active", "source": "news", "published_at": nil},
	)
	insert("topic_analyses",
		bson.M{"_id": "live-active:run-2", "topic_id": "live-active", "evaluated_at": t2, "summary": "mới", "development": "Diễn biến"},
		bson.M{"_id": "live-active:run-1", "topic_id": "live-active", "evaluated_at": t1, "summary": "cũ"},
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
		bson.M{"_id": "obs-3", "content_item_id": "item-3", "source": "threads", "url": "https://threads.net/t", "collected_at": "2026-12-04T10:00:00Z",
			"author": bson.M{"display_name": nil, "username": "tin.nhanh"}},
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

	if named, err := store.Evidence(ctx, []string{"doc-3"}, 5); err != nil || len(named) != 1 || *named[0].DisplayName != "@tin.nhanh" {
		t.Fatalf("a channel with only an account name = %+v, %v", named, err)
	}

	topics, err := store.Topics(ctx)
	if err != nil || len(topics) != 3 {
		t.Fatalf("topics = %+v, %v (want the two live topics and the archived one with a trend)", topics, err)
	}
	byID := map[string]TopicRecord{}
	for _, topic := range topics {
		byID[topic.ID] = topic
	}
	active := byID["live-active"]
	if active.DisplayName() != "Giá vàng" || active.Domain == nil || *active.Domain != "DRAMA" || !active.Hidden || !active.Written() ||
		*active.Risk != "HIGH" || *active.RiskReason != "Tin chưa kiểm chứng" || *active.Subject != "vàng" || !slices.Equal(active.DocumentIDs, []string{"doc-1", "doc-2"}) || len(active.Events) != 1 ||
		len(active.SelectedPosts) != 1 || *active.Guidance.Marketing.Stance != "RIDE" || active.Guidance.SocialManagement.Actions == nil || active.Dynamics.Posts != 9 {
		t.Fatalf("active topic = %+v", active)
	}
	// The largest part comes first, and one without a summary is not shown yet.
	if facets := active.Facets; len(facets) != 2 || facets[0].ID != "f-large" || facets[0].Size != 40 || facets[0].New24h != 9 || facets[1].ID != "f-small" ||
		*facets[1].Summary != "Nhẫn tăng." || !slices.Equal(facets[1].DocumentIDs, []string{"doc-1"}) {
		t.Fatalf("facets = %+v", facets)
	}
	if plain := byID["live-plain"]; plain.Hidden || plain.Written() || *plain.Domain != "SPORTS" || plain.Guidance != nil || plain.Dynamics != nil {
		t.Fatalf("a null hidden field and missing analysis = %+v", plain)
	}
	if archived := byID["live-archived-with-trend"]; archived.AbsorbedInto == nil || *archived.AbsorbedInto != "live-active" {
		t.Fatalf("absorbed topic = %+v", archived)
	}

	trends, err := store.Trends(ctx, []string{"live-archived-with-trend", "series-topic"})
	if err != nil || len(trends) != 1 || !trends[0].FalseAlarm || trends[0].Usable() || trends[0].PeakPosts != 70 {
		t.Fatalf("trends = %+v, %v", trends, err)
	}

	if trends, err = store.Trends(ctx, []string{"live-active"}); err != nil || len(trends) != 2 || trends[0].ID != "trend-2" || !trends[0].IsOpen() || !trends[1].End().Equal(t1) {
		t.Fatalf("trends of a topic that was hot twice = %+v, %v", trends, err)
	}

	evals, err := store.Evaluations(ctx, []string{"live-active"})
	if err != nil || !evals.At.Equal(t2) || evals.PreviousAt == nil || !evals.PreviousAt.Equal(t1) || evals.Current["live-active"].Recent != 25 ||
		evals.Current["live-active"].Posts != 40 || *evals.Current["live-active"].Interactions != 700 || evals.Previous["live-active"] != (ranking.Activity{Recent: 10, Posts: 12}) {
		t.Fatalf("evaluations = %+v, %v", evals, err)
	}
	// A previous run that did not store interactions cannot be compared, so no topic gets a previous rank.
	if _, err := database.Collection("topic_observations").UpdateByID(ctx, "o1", bson.M{"$unset": bson.M{"interactions": ""}}); err != nil {
		t.Fatal(err)
	}
	if evals, err = store.Evaluations(ctx, []string{"live-active"}); err != nil || len(evals.Previous) != 0 || evals.PreviousAt != nil || len(evals.Current) != 1 {
		t.Fatalf("evaluations after a run without interactions = %+v, %v", evals, err)
	}
	activity, err := store.LifecycleSeries(ctx, "live-active")
	if err != nil || len(activity) != 3 || activity[0].Status != "ENDED" || activity[1].Status != "NONE" || activity[2].Posts != 25 || activity[2].Status != "RISING" {
		t.Fatalf("activity = %+v, %v", activity, err)
	}
	// 18:00 UTC on 04/12 is already 05/12 in Vietnam; a post without a date is not counted.
	daily, err := store.DailyCounts(ctx, "live-active")
	if err != nil || len(daily) != 1 || daily[0].Date != "2026-12-05" || daily[0].Counts["news"] != 1 || daily[0].Counts["tiktok"] != 1 {
		t.Fatalf("daily = %+v, %v", daily, err)
	}
	timeline, err := store.Timeline(ctx, "live-active")
	if err != nil || len(timeline) != 2 || *timeline[0].Summary != "cũ" || *timeline[1].Development != "Diễn biến" {
		t.Fatalf("timeline = %+v, %v", timeline, err)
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
		bson.M{"$set": bson.M{"last_seen_at": t2.Add(time.Hour), "size": 99, "analysis": bson.M{"summary": "Tóm tắt mới"}}}); err != nil {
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
