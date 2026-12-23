package pipelinemongo

import (
	"context"
	"errors"
	"slices"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"go.mongodb.org/mongo-driver/v2/bson"
)

// TestExpireRunDetailsAgainstMongo deletes only the detail of old, unpinned, finished live runs and never the newest one.
func TestExpireRunDetailsAgainstMongo(t *testing.T) {
	ctx := context.Background()
	db := devToolsDatabase(t)
	now := time.Date(2026, 12, 20, 0, 0, 0, 0, time.UTC)
	limit := now.Add(-7 * 24 * time.Hour)
	processing := bson.A{bson.M{"name": "CLUSTER_DOCUMENTS", "status": "COMPLETED"}}
	run := func(id, status string, finished any, extra bson.M) {
		document := bson.M{"_id": id, "command_id": id, "status": status, "finished_at": finished, "steps": processing, "revision": int64(1), "parameters": bson.M{}}
		for key, value := range extra {
			document[key] = value
		}
		insert(t, db, "pipeline_runs", document)
		for _, collection := range runDetailCollections {
			insert(t, db, collection, bson.M{"_id": id + ":" + collection, "run_id": id})
		}
		insert(t, db, "topic_observations", bson.M{"_id": id + ":t", "run_id": id})
	}
	run("old", "COMPLETED", limit.Add(-time.Second), nil)
	run("old-failed", "FAILED", limit.Add(-time.Hour), nil)
	run("pinned", "COMPLETED", limit.Add(-48*time.Hour), bson.M{"pinned": true})
	run("series", "COMPLETED", limit.Add(-48*time.Hour), bson.M{"parameters": bson.M{"topic_namespace": "series-a"}})
	run("at-limit", "COMPLETED", limit, nil)
	run("running", "RUNNING", nil, nil)
	repo, err := NewRunDetailRepository(db)
	if err != nil {
		t.Fatal(err)
	}
	expired, err := repo.ExpireDetails(ctx, limit, now, 10)
	if err != nil || !slices.Equal(expired, []string{"old-failed", "old"}) {
		t.Fatalf("expired = %v %v", expired, err)
	}
	for _, collection := range runDetailCollections {
		if left := count(t, db, collection, bson.M{}); left != 4 {
			t.Fatalf("%s left %d", collection, left)
		}
	}
	if count(t, db, "topic_observations", bson.M{}) != 6 || count(t, db, "pipeline_runs", bson.M{}) != 6 ||
		count(t, db, "pipeline_runs", bson.M{"details_expired_at": now}) != 2 {
		t.Fatal("runs and topic numbers must stay, and expired runs must be marked")
	}
	if again, err := repo.ExpireDetails(ctx, limit, now, 10); err != nil || len(again) != 0 {
		t.Fatalf("second check = %v %v", again, err)
	}
	// Even when everything is old, the newest completed live run keeps its detail.
	if later, err := repo.ExpireDetails(ctx, now.Add(time.Hour), now, 10); err != nil || len(later) != 0 {
		t.Fatalf("newest run expired: %v %v", later, err)
	}

	if _, err := repo.SetPinned(ctx, "old", true); !errors.Is(err, model.ErrRunDetailsExpired) {
		t.Fatalf("pin expired: %v", err)
	}
	if _, err := repo.SetPinned(ctx, "missing", true); !errors.Is(err, model.ErrRunNotFound) {
		t.Fatalf("pin missing: %v", err)
	}
	if released, err := repo.SetPinned(ctx, "pinned", false); err != nil || released.Pinned || released.Revision != 2 {
		t.Fatalf("release: %+v %v", released, err)
	}
	if expired, err := repo.ExpireDetails(ctx, limit, now, 10); err != nil || !slices.Equal(expired, []string{"pinned"}) {
		t.Fatalf("released run = %v %v", expired, err)
	}
}

// TestSourceHealthAgainstMongo returns the newest completed crawl per source and ignores failed ones.
func TestSourceHealthAgainstMongo(t *testing.T) {
	ctx := context.Background()
	db := devToolsDatabase(t)
	at := time.Date(2026, 12, 20, 0, 0, 0, 0, time.UTC)
	insert(t, db, "scraper_runs",
		bson.M{"source": "news", "status": "COMPLETED", "finished_at": at.Add(-6 * time.Hour)}, bson.M{"source": "news", "status": "COMPLETED", "finished_at": at},
		bson.M{"source": "news", "status": "FAILED", "finished_at": at.Add(time.Hour)}, bson.M{"source": "tiktok", "status": "FAILED", "finished_at": at},
		bson.M{"source": "threads", "status": "COMPLETED", "finished_at": nil})
	repo, err := NewSourceHealthRepository(db)
	if err != nil {
		t.Fatal(err)
	}
	times, err := repo.LastSuccess(ctx)
	if err != nil || len(times) != 1 || !times["news"].Equal(at) {
		t.Fatalf("times = %v %v", times, err)
	}
}
