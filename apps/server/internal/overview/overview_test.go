package overview

import (
	"context"
	"fmt"
	"os"
	"testing"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

var now = time.Date(2026, 11, 24, 10, 0, 0, 0, time.UTC) // 17:00 in UTC+7

// row builds a scraper run that started some hours before now.
func row(source string, hoursAgo float64, posts int64) scraperRow {
	started := now.Add(-time.Duration(hoursAgo * float64(time.Hour)))
	r := scraperRow{Source: source, StartedAt: &started}
	r.Counts.ItemsPublished = posts
	return r
}

// TestPostsOfSumsWindowsAndLocalDays splits runs into the last 24 h, the 24 h before and 7 days, by UTC+7 day.
func TestPostsOfSumsWindowsAndLocalDays(t *testing.T) {
	posts, series := postsOf([]scraperRow{row("news", 1, 10), row("threads", 20, 5), row("news", 30, 7), row("news", 24*8, 100), {Source: "news"}}, now)
	if posts != (Posts{Last24h: 15, Previous24h: 7, Last7d: 22}) {
		t.Fatalf("posts = %+v", posts)
	}
	want := []DayPosts{{Day: "2026-11-16", Source: "news", Posts: 100}, {Day: "2026-11-23", Source: "news", Posts: 7}, {Day: "2026-11-23", Source: "threads", Posts: 5}, {Day: "2026-11-24", Source: "news", Posts: 10}}
	if fmt.Sprint(series) != fmt.Sprint(want) {
		t.Fatalf("series = %+v, want %+v", series, want)
	}
}

// TestLoadAgainstMongo merges recent scraper and pipeline runs newest first and names the failed step.
func TestLoadAgainstMongo(t *testing.T) {
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	ctx := context.Background()
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatal(err)
	}
	database := client.Database(fmt.Sprintf("overview_test_%d", time.Now().UnixNano()))
	t.Cleanup(func() { _ = database.Drop(ctx); _ = client.Disconnect(ctx) })
	at := func(hours int) time.Time { return now.Add(-time.Duration(hours) * time.Hour) }
	if _, err := database.Collection(scraperRuns).InsertMany(ctx, []any{
		bson.M{"_id": "s-new", "source": "news", "trigger": "SCHEDULED", "queued": true, "status": "COMPLETED", "requested_at": at(1), "started_at": at(1), "counts": bson.M{"items_published": 12}},
		bson.M{"_id": "s-old", "source": "tiktok", "trigger": "MANUAL", "status": "FAILED", "requested_at": at(72), "started_at": at(72), "counts": bson.M{"items_published": 3},
			"error": bson.M{"code": "CHALLENGE_REQUIRED", "message": "captcha"}},
	}); err != nil {
		t.Fatal(err)
	}
	if _, err := database.Collection(pipelineRuns).InsertOne(ctx, bson.M{"_id": "p-1", "kind": "INGEST", "trigger": "SCHEDULED", "status": "FAILED", "requested_at": at(2),
		"steps": bson.A{bson.M{"name": "SEAL_INPUT", "status": "COMPLETED", "attempts": bson.A{bson.M{"status": "COMPLETED", "started_at": at(2), "finished_at": at(1)}}}, bson.M{"name": "EMBED_DOCUMENTS", "status": "FAILED"}},
		"error": bson.M{"code": "STEP_FAILED", "message": "modal"}}); err != nil {
		t.Fatal(err)
	}
	repository, err := NewRepository(database)
	if err != nil {
		t.Fatal(err)
	}
	overview, err := repository.Load(ctx, now)
	if err != nil {
		t.Fatal(err)
	}
	if overview.Posts.Last24h != 12 || overview.Posts.Last7d != 15 {
		t.Fatalf("posts = %+v", overview.Posts)
	}
	ids := []string{}
	for _, run := range overview.Runs {
		if want := map[string]string{"s-new": "QUEUE", "s-old": "MANUAL", "p-1": "SCHEDULED"}[run.ID]; run.Trigger != want {
			t.Fatalf("%s trigger = %q, want %q", run.ID, run.Trigger, want)
		}
		ids = append(ids, run.ID)
	}
	if fmt.Sprint(ids) != "[s-new p-1 s-old]" {
		t.Fatalf("runs = %v (newest first, each once; the old run is one of the newest few)", ids)
	}
	if ran := overview.Runs[1].Worked; ran == nil || ran.MS != time.Hour.Milliseconds() || ran.Since != nil || overview.Runs[0].Worked != nil {
		t.Fatalf("worked = %+v; only processing runs have it", ran)
	}
	if overview.Runs[1].FailedStep != "EMBED_DOCUMENTS" || overview.Runs[2].Error == nil || overview.Runs[2].Error.Code != "CHALLENGE_REQUIRED" {
		t.Fatalf("failure details = %+v %+v", overview.Runs[1], overview.Runs[2])
	}
}
