package analytics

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

// TestReinstateTopic brings back a merged and a taken-down topic exactly as REVIEW_TOPICS found them.
func TestReinstateTopic(t *testing.T) {
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	ctx := context.Background()
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatalf("connect: %v", err)
	}
	database := client.Database(fmt.Sprintf("analytics_checks_test_%d", time.Now().UnixNano()))
	t.Cleanup(func() { _ = database.Drop(ctx); _ = client.Disconnect(ctx) })
	insert := func(collection string, documents ...any) {
		t.Helper()
		if _, err := database.Collection(collection).InsertMany(ctx, documents); err != nil {
			t.Fatalf("insert %s: %v", collection, err)
		}
	}
	at := time.Date(2026, 12, 3, 5, 0, 0, 0, time.UTC)
	removal := func(reason string, into any, check string) bson.M {
		return bson.M{"reason": reason, "into": into, "check_id": check, "run_id": "r2", "at": at}
	}
	topic := func(id string, extra bson.M) bson.M {
		doc := bson.M{"_id": id, "name": id, "namespace": nil, "created_at": at, "last_seen_at": at, "size": 3, "lifecycle_status": "ACTIVE"}
		for key, value := range extra {
			doc[key] = value
		}
		return doc
	}
	insert("topics",
		topic("old", bson.M{"matter": "Rộng", "name_override": "Tên người đặt", "events": bson.A{
			bson.M{"date": "2026-12-01", "text": "A"}, bson.M{"date": "2026-12-02", "text": "B", "moved_from": "young", "moved_by": "merge"}}}),
		topic("young", bson.M{"lifecycle_status": "ARCHIVED", "removed": removal("DUPLICATE", "old", "merge")}),
		topic("part", bson.M{"lifecycle_status": "ARCHIVED", "removed": removal("DUPLICATE", "old", "merge-2")}),
		topic("kane", bson.M{"lifecycle_status": "ARCHIVED", "removed": removal("OFF_MATTER", nil, "gone"), "check": bson.M{"outcome": "REMOVED"}}),
		topic("older", bson.M{"lifecycle_status": "ARCHIVED", "removed": removal("DUPLICATE", "young", "first")}))
	insert("topic_checks",
		bson.M{"_id": "merge", "kind": "PAIR", "run_id": "r2", "topic_id": "old", "other_topic_id": "young", "evaluated_at": at, "outcome": "MERGED",
			"signals": bson.A{}, "probabilities": bson.M{"SAME": 0.98}, "similarity": 0.93, "shared": 0.4, "undone_at": nil,
			"matter_before": "Hẹp", "matter_after": "Rộng"},
		bson.M{"_id": "merge-2", "kind": "NAME", "run_id": "r2", "topic_id": "old", "other_topic_id": "part", "evaluated_at": at, "outcome": "MERGED",
			"signals": bson.A{"IDENTICAL_NAME"}, "probabilities": bson.M{}, "undone_at": nil, "matter_before": "Hẹp", "matter_after": "Rộng"},
		bson.M{"_id": "gone", "kind": "MATTER", "run_id": "r2", "topic_id": "kane", "other_topic_id": nil, "evaluated_at": at, "outcome": "REMOVED",
			"signals": bson.A{"CLUSTER_DROPPED"}, "probabilities": bson.M{"UNDER_THIRD": 1.0}, "sampled": 30, "posts": 657, "undone_at": nil})
	insert("topic_assignments",
		bson.M{"_id": "d1", "topic_id": "old", "cluster_topic_id": "old"},
		bson.M{"_id": "d2", "topic_id": "old", "moved_from": "young", "moved_by": "merge", "cluster_topic_id": "old", "cluster_moved_by": "merge"},
		// A second topic merged in the same run stays merged when the first comes back.
		bson.M{"_id": "d3", "topic_id": "old", "moved_from": "part", "moved_by": "merge-2", "cluster_topic_id": "old", "cluster_moved_by": "merge-2"})
	insert("run_documents", bson.M{"_id": "r2:d2", "run_id": "r2", "topic_id": "old", "moved_from": "young", "moved_by": "merge"},
		bson.M{"_id": "r3:d2", "run_id": "r3", "topic_id": "old"})
	insert("trends", bson.M{"_id": "t", "namespace": nil, "topic_id": "old", "moved_from": "young", "moved_by": "merge", "status": "EMERGING", "started_at": at, "updated_at": at})
	insert("topic_observations", bson.M{"_id": "r1:young", "topic_id": "young", "trend_id": "t", "observed_at": at.Add(-time.Hour), "posts_24h": 41},
		bson.M{"_id": "r2:old", "topic_id": "old", "trend_id": "t", "observed_at": at, "posts_24h": 50})
	repository, err := NewRepository(database)
	if err != nil {
		t.Fatal(err)
	}

	checks, err := repository.ListTopicChecks(ctx, "young")
	if err != nil || len(checks) != 1 || checks[0].Outcome != "MERGED" || checks[0].Survivor || checks[0].Other.ID != "old" ||
		checks[0].Other.Name != "Tên người đặt" || *checks[0].Similarity != 0.93 || checks[0].UndoneAt != nil {
		t.Fatalf("checks of a merged topic = %+v, %v", checks, err)
	}
	if checks, err = repository.ListTopicChecks(ctx, "none"); err != nil || checks == nil || len(checks) != 0 {
		t.Fatalf("no checks = %v, %v", checks, err)
	}
	detail, err := repository.Detail(ctx, "trends", "t", "")
	if err != nil || len(detail.Trends) != 1 || len(detail.Trends[0].Observations) != 2 {
		t.Fatalf("a moved trend keeps its earlier runs: %+v, %v", detail.Trends, err)
	}
	list, err := repository.List(ctx, "topics", ListQuery{Number: 1, Size: 10, Activity: "ARCHIVED", Sort: "name"})
	if err != nil || len(list.Items) != 4 || list.Items[0].Removed == nil || *list.Items[0].Removed != "OFF_MATTER" {
		t.Fatalf("archived list = %+v, %v", list.Items, err)
	}

	for id, want := range map[string]error{"missing": ErrTopicNotFound, "old": ErrActionConflict, "older": ErrActionConflict} {
		if err := repository.ReinstateTopic(ctx, id); !errors.Is(err, want) {
			t.Errorf("reinstate %s = %v, want %v", id, err, want)
		}
	}
	for _, id := range []string{"young", "kane"} {
		if err := repository.ReinstateTopic(ctx, id); err != nil {
			t.Fatalf("reinstate %s: %v", id, err)
		}
		if err := repository.ReinstateTopic(ctx, id); !errors.Is(err, ErrActionConflict) {
			t.Errorf("reinstate %s twice = %v", id, err)
		}
		var stored bson.M
		if err := database.Collection("topics").FindOne(ctx, bson.M{"_id": id}).Decode(&stored); err != nil {
			t.Fatal(err)
		}
		_, removed := stored["removed"]
		_, checked := stored["check"]
		if removed || checked || stored["lifecycle_status"] != "ACTIVE" || stored["review_locked"] != true {
			t.Errorf("%s = %v", id, stored)
		}
	}
	for collection, filter := range map[string]bson.M{
		"topic_assignments": {"_id": "d2", "topic_id": "young", "cluster_topic_id": "young", "moved_by": nil, "cluster_moved_by": nil},
		"run_documents":     {"_id": "r2:d2", "topic_id": "young"},
		"trends":            {"_id": "t", "topic_id": "young", "moved_by": nil},
		// The wider matter stays while the second topic is merged.
		"topics":       {"_id": "old", "matter": "Rộng", "events": bson.M{"$size": 1}},
		"topic_checks": {"_id": "merge", "undone_at": bson.M{"$type": "date"}},
	} {
		if count, err := database.Collection(collection).CountDocuments(ctx, filter); err != nil || count != 1 {
			t.Errorf("%s after undoing the merge: %d, %v", collection, count, err)
		}
	}
	if count, err := database.Collection("topic_assignments").CountDocuments(ctx, bson.M{"_id": "d1", "topic_id": "old"}); err != nil || count != 1 {
		t.Errorf("posts of the survivor must stay: %d, %v", count, err)
	}
	if count, err := database.Collection("topic_assignments").CountDocuments(ctx, bson.M{"_id": "d3", "topic_id": "old", "moved_by": "merge-2"}); err != nil || count != 1 {
		t.Errorf("posts of another merged topic must stay: %d, %v", count, err)
	}
	if err := repository.ReinstateTopic(ctx, "part"); err != nil {
		t.Fatal(err)
	}
	if count, err := database.Collection("topics").CountDocuments(ctx, bson.M{"_id": "old", "matter": "Hẹp"}); err != nil || count != 1 {
		t.Errorf("the matter must come back with the last topic: %d, %v", count, err)
	}
	actions, err := repository.ListActions(ctx, "kane")
	if err != nil || len(actions) != 1 || actions[0].Action != ActionReinstate || *actions[0].Reason != "OFF_MATTER" {
		t.Fatalf("history = %+v, %v", actions, err)
	}
}
