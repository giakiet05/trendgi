package topicmigration

import (
	"context"
	"fmt"
	"os"
	"reflect"
	"testing"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// TestMigrationArchivesThePreviousModel converts old rows, leaves new ones alone and changes nothing when repeated.
func TestMigrationArchivesThePreviousModel(t *testing.T) {
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	ctx := context.Background()
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatal(err)
	}
	db := client.Database(fmt.Sprintf("topicmigration_test_%d", time.Now().UnixNano()))
	t.Cleanup(func() { _ = db.Drop(ctx); _ = client.Disconnect(ctx) })
	insert := func(collection string, documents ...any) {
		t.Helper()
		if _, err := db.Collection(collection).InsertMany(ctx, documents); err != nil {
			t.Fatal(err)
		}
	}
	at := time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC)
	hours := func(n int) time.Time { return at.Add(time.Duration(n) * time.Hour) }
	analysis := func(scope, name string) bson.M {
		return bson.M{"name": name, "summary": "S", "scope": scope, "domain": "NEWS", "model": "m", "analyzed_run_id": "r1", "analyzed_at": at, "coherence": "COHERENT"}
	}
	insert("topics",
		bson.M{"_id": "event", "namespace": nil, "name": "kw", "keywords": bson.A{}, "created_by_run_id": "r1", "last_run_id": "r2", "lifecycle_status": "ACTIVE", "analysis": analysis("EVENT", "Storm")},
		bson.M{"_id": "general", "namespace": nil, "name": "kw", "created_by_run_id": "r1", "last_run_id": "r1", "analysis": analysis("GENERAL", "Football")},
		bson.M{"_id": "named", "namespace": nil, "name": "kw", "name_override": "Mine", "analysis": analysis("EVENT", "Other")},
		bson.M{"_id": "noise", "namespace": nil, "name": "kw", "analysis": analysis("NOISE", "Chatter")},
		bson.M{"_id": "rescued", "namespace": nil, "name": "kw", "analysis": analysis("NOISE", "Real"), "category_override": bson.M{"value": "EVENT"}},
		bson.M{"_id": "series", "namespace": "bt-old", "name": "kw", "analysis": analysis("EVENT", "Series")},
		bson.M{"_id": "new", "namespace": nil, "name": "New", "confirmed": true, "lifecycle_status": "ACTIVE"})
	insert("trends",
		bson.M{"_id": "t-open", "topic_id": "event", "namespace": nil, "status": "STABLE", "title": "Storm", "title_override": "Storm Yagi", "created_at": at, "last_observed_at": hours(9), "updated_at": hours(9),
			"waves": bson.A{bson.M{"wave": 1, "started_at": hours(1)}}, "latest_score": bson.M{"score": 0.4}, "story_events": bson.A{bson.M{"date": "2026-12-01", "text": "Landfall", "major": true}},
			"analysis": bson.M{"title": "Storm", "development": "D", "entities": bson.A{"Yagi"}, "sentiment_choice": "NEGATIVE", "risk": "HIGH",
				"guidance": bson.M{"marketing": bson.M{"stance": "AVOID", "rationale": "R", "actions": bson.A{"A"}, "probabilities": bson.M{"AVOID": 0.9}}}}},
		bson.M{"_id": "t-ended", "topic_id": "general", "namespace": nil, "status": "ENDED", "title": "Final", "created_at": at, "ended_at": hours(5), "updated_at": hours(5), "waves": bson.A{}},
		bson.M{"_id": "t-named", "topic_id": "named", "namespace": nil, "status": "DISMISSED", "title": "x", "title_override": "Theirs", "created_at": at, "updated_at": hours(2), "dismissed_by": "user", "label": bson.M{"value": "FALSE_ALARM"}},
		bson.M{"_id": "t-candidate", "topic_id": "series", "namespace": "bt-old", "status": "CANDIDATE", "title": "x", "created_at": at, "updated_at": at},
		bson.M{"_id": "t-new", "topic_id": "new", "namespace": nil, "status": "RISING", "open_reason": "growing", "posts_24h": 50})
	insert("trend_observations", bson.M{"trend_id": "t-open", "items": 70, "observed_at": hours(2), "detection": bson.M{"window_hours": 24}},
		bson.M{"trend_id": "t-open", "items": 90, "observed_at": hours(3), "detection": bson.M{"window_hours": 24}})
	old := func(run, topic, document string, hour int) bson.M {
		return bson.M{"_id": run + ":" + document, "run_id": run, "topic_id": topic, "document_id": document, "content_item_id": "i" + document, "source": "news", "published_at": at, "evaluated_at": hours(hour)}
	}
	insert("topic_assignments", old("r1", "event", "d1", 1), old("r2", "event", "d1", 2), old("r1", "event", "moved", 1), old("r2", "general", "moved", 2),
		old("bt", "series", "d1", 1), old("r0", "deleted", "d9", 0),
		bson.M{"_id": "live:d5", "namespace": nil, "document_id": "d5", "topic_id": "new", "evaluated_at": at})
	insert("content_items", bson.M{"_id": "id1", "topic_membership": bson.M{"topic_id": "event"}}, bson.M{"_id": "id2"})

	dump := func() map[string][]bson.M {
		t.Helper()
		rows := map[string][]bson.M{}
		for _, name := range []string{"topics", "trends", "topic_assignments", "content_items"} {
			cursor, err := db.Collection(name).Find(ctx, bson.M{}, options.Find().SetSort(bson.M{"_id": 1}))
			if err != nil {
				t.Fatal(err)
			}
			var found []bson.M
			if err := cursor.All(ctx, &found); err != nil {
				t.Fatal(err)
			}
			rows[name] = found
		}
		return rows
	}
	untouched := dump()
	dry, err := Run(ctx, db, true)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(untouched, dump()) {
		t.Fatal("a dry run wrote to the database")
	}
	applied, err := Run(ctx, db, false)
	if err != nil {
		t.Fatal(err)
	}
	if applied.Topics != 6 || applied.HiddenTopics != 1 || applied.Trends != 3 || applied.ClosedTrends != 1 || applied.RemovedCandidates != 1 ||
		applied.NamesKept != 1 || len(applied.NameConflicts) != 1 || applied.OldAssignments != 6 || applied.ItemMemberships != 1 {
		t.Fatalf("report = %+v", applied)
	}
	if dry.Topics != applied.Topics || dry.Trends != applied.Trends || dry.RemovedCandidates != applied.RemovedCandidates || dry.OldAssignments != applied.OldAssignments ||
		dry.HiddenTopics != applied.HiddenTopics || dry.NamesKept != applied.NamesKept || dry.ItemMemberships != applied.ItemMemberships {
		t.Fatalf("dry run %+v differs from %+v", dry, applied)
	}
	if applied.Before["topic_assignments"] != 7 || applied.After["topic_assignments"] != 4 || applied.After["trends"] != 4 {
		t.Fatalf("counts %v -> %v", applied.Before, applied.After)
	}

	read := func(collection, id string) bson.M {
		t.Helper()
		var row bson.M
		if err := db.Collection(collection).FindOne(ctx, bson.M{"_id": id}, options.FindOne()).Decode(&row); err != nil {
			t.Fatalf("%s %s: %v", collection, id, err)
		}
		return row
	}
	sub := func(row bson.M, key string) bson.M {
		values := bson.M{}
		for _, element := range row[key].(bson.D) {
			values[element.Key] = element.Value
		}
		return values
	}
	event := read("topics", "event")
	if event["name"] != "Storm" || event["name_override"] != "Storm Yagi" || event["domain"] != "NEWS" || event["archived_model"] != true || event["lifecycle_status"] != "ARCHIVED" ||
		event["confirmed"] != true || event["keywords"] != nil || len(event["events"].(bson.A)) != 1 || event["hidden"] != nil {
		t.Fatalf("event topic = %v", event)
	}
	if got := sub(event, "analysis"); got["sentiment"] != "NEGATIVE" || got["risk"] != "HIGH" || got["development"] != "D" || got["review_status"] != "OK" || got["summary"] != "S" ||
		sub(got, "marketing")["stance"] != "AVOID" || sub(got, "marketing")["probabilities"] != nil {
		t.Fatalf("event analysis = %v", got)
	}
	if general := read("topics", "general"); general["name"] != "Final" || general["confirmed"] != false {
		t.Fatalf("general topic = %v", general)
	}
	if named := read("topics", "named"); named["name_override"] != "Mine" || applied.NameConflicts[0].TrendTitle != "Theirs" {
		t.Fatalf("named topic = %v, conflicts = %v", named, applied.NameConflicts)
	}
	if noise := read("topics", "noise"); sub(noise, "hidden")["reason"] != "OTHER" || read("topics", "rescued")["hidden"] != nil {
		t.Fatalf("noise topic = %v", noise)
	}
	open := read("trends", "t-open")
	if open["status"] != "ENDED" || open["end_reason"] != "ARCHIVED" || open["peak_posts"] != int64(90) || open["started_at"] != bson.NewDateTimeFromTime(hours(1)) ||
		open["ended_at"] != bson.NewDateTimeFromTime(hours(9)) || open["latest_score"] != nil || open["analysis"] != nil {
		t.Fatalf("open trend = %v", open)
	}
	if named := read("trends", "t-named"); named["status"] != "DISMISSED" || sub(named, "label")["value"] != "FALSE_ALARM" {
		t.Fatalf("dismissed trend = %v", named)
	}
	if read("trends", "t-new")["status"] != "RISING" || read("topics", "new")["lifecycle_status"] != "ACTIVE" {
		t.Fatal("rows of the new pipeline changed")
	}
	if moved := read("topic_assignments", "live:moved"); moved["topic_id"] != "general" || moved["cluster_run_id"] != "r2" {
		t.Fatalf("moved document = %v", moved)
	}
	if series := read("topic_assignments", "bt-old:d1"); series["namespace"] != "bt-old" || read("topic_assignments", "live:d1")["run_id"] != "r2" {
		t.Fatalf("series document = %v", series)
	}
	converted := dump()
	again, err := Run(ctx, db, false)
	if err != nil || again.Topics+again.Trends+again.OldAssignments+again.ItemMemberships+again.RemovedCandidates != 0 {
		t.Fatalf("second run = %+v, %v", again, err)
	}
	if !reflect.DeepEqual(converted, dump()) {
		t.Fatal("repeating the migration changed rows")
	}
}
