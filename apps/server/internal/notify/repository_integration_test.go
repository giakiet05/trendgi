package notify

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

func notifyTestDatabase(t *testing.T) *mongo.Database {
	t.Helper()
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	ctx := context.Background()
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatal(err)
	}
	db := client.Database(fmt.Sprintf("notify_test_%d", time.Now().UnixNano()))
	t.Cleanup(func() { _ = db.Drop(ctx); _ = client.Disconnect(ctx) })
	return db
}

func TestRepositorySettingsCASAndTelemetry(t *testing.T) {
	db := notifyTestDatabase(t)
	ctx := context.Background()
	repo, err := NewRepository(db)
	if err != nil {
		t.Fatal(err)
	}

	initial, err := repo.GetSettings(ctx)
	if err != nil || initial.Revision != 0 || initial.EmailEnabled {
		t.Fatalf("unexpected initial settings: %+v, err=%v", initial, err)
	}

	now := time.Now().UTC().Truncate(time.Millisecond)
	update := SettingsUpdate{
		EmailEnabled:    true,
		EmailRecipients: []string{"ops@example.com"},
		TelegramEnabled: true,
		TelegramChatIDs: []string{"-100123"},
		OnAutoApprove:   true,
		OnAlerts:        true,
		OnNewTrend:      true,
		Digest:          DigestSchedule{Enabled: true, AnchorTime: "07:30", IntervalMinutes: 720, Timezone: "Asia/Ho_Chi_Minh"},
	}
	saved, err := repo.UpdateSettings(ctx, 0, update, now)
	if err != nil || saved.Revision != 1 {
		t.Fatalf("unexpected saved settings: %+v, err=%v", saved, err)
	}

	if _, err := repo.UpdateSettings(ctx, 0, update, now); !errors.Is(err, ErrRevisionConflict) {
		t.Fatalf("expected ErrRevisionConflict, got %v", err)
	}

	errText := "email: timeout"
	if err := repo.RecordDelivery(ctx, nil, &errText, &now); err != nil {
		t.Fatal(err)
	}
	if err := repo.RecordDigestSlot(ctx, now); err != nil {
		t.Fatal(err)
	}
	if err := repo.RecordNotifiedTrends(ctx, map[string]string{"tr-1": "RISING"}); err != nil {
		t.Fatal(err)
	}

	loaded, err := repo.GetSettings(ctx)
	if err != nil {
		t.Fatal(err)
	}
	if loaded.LastError == nil || *loaded.LastError != errText || loaded.LastDigestSlot == nil || loaded.LastNotifiedTrends["tr-1"] != "RISING" {
		t.Fatalf("unexpected reloaded telemetry: %+v", loaded)
	}

	// Successful delivery clears last_error.
	sentAt := now.Add(time.Minute)
	if err := repo.RecordDelivery(ctx, &sentAt, nil, nil); err != nil {
		t.Fatal(err)
	}
	loaded, err = repo.GetSettings(ctx)
	if err != nil {
		t.Fatal(err)
	}
	if loaded.LastError != nil || loaded.LastSentAt == nil {
		t.Fatalf("expected last_error cleared and last_sent_at set: %+v", loaded)
	}
}

func TestRepositoryDigestAndAlerts(t *testing.T) {
	db := notifyTestDatabase(t)
	ctx := context.Background()
	repo, err := NewRepository(db)
	if err != nil {
		t.Fatal(err)
	}
	now := time.Now().UTC().Truncate(time.Millisecond)

	// Seed pipeline runs: 1 live failed, 1 backtest failed (must be ignored).
	_, _ = db.Collection(pipelineRunsCollection).InsertMany(ctx, []any{
		bson.M{
			"_id": "live-fail", "namespace": nil, "status": "FAILED", "requested_at": now, "updated_at": now,
			"steps": []bson.M{{"name": "ANALYZE_TOPICS", "status": "FAILED"}},
			"error": bson.M{"code": "LLM_TIMEOUT", "message": "OpenAI timed out"},
		},
		bson.M{
			"_id": "bt-fail", "namespace": "backtest:s1", "status": "FAILED", "requested_at": now.Add(time.Minute), "updated_at": now,
		},
	})
	// Topics & Trends (live + backtest)
	_, _ = db.Collection(topicsCollection).InsertMany(ctx, []any{
		bson.M{"_id": "tp-1", "namespace": nil, "name": "Raw", "name_override": "Concert HN", "analysis": bson.M{"summary": "Hot"}, "hidden": nil, "lifecycle_status": "ACTIVE"},
		bson.M{"_id": "tp-arch", "namespace": nil, "hidden": nil, "lifecycle_status": "ARCHIVED"},
		bson.M{"_id": "tp-bt", "namespace": "backtest:s1", "hidden": nil, "lifecycle_status": "ACTIVE"},
	})
	_, _ = db.Collection(trendsCollection).InsertMany(ctx, []any{
		bson.M{"_id": "tr-1", "topic_id": "tp-1", "namespace": nil, "dismissed_by": nil, "status": "FALLING", "posts_24h": 41, "peak_posts": 90, "updated_at": now},
		bson.M{"_id": "tr-end", "topic_id": "tp-1", "namespace": nil, "dismissed_by": nil, "status": "ENDED", "end_reason": "COOLED_DOWN", "peak_posts": 50, "updated_at": now},
		bson.M{"_id": "tr-hidden", "topic_id": "tp-1", "namespace": nil, "dismissed_by": nil, "status": "ENDED", "end_reason": "TOPIC_HIDDEN", "updated_at": now},
		bson.M{"_id": "tr-bt", "topic_id": "tp-bt", "namespace": "backtest:s1", "dismissed_by": nil, "status": "RISING", "title": "BT", "updated_at": now},
	})
	// Keywords & Proposals
	_, _ = db.Collection(keywordsCollection).InsertMany(ctx, []any{
		bson.M{"_id": "kw-1", "is_active": true, "activated_at": now.Add(-2 * time.Hour)},
		bson.M{"_id": "kw-2", "is_active": false, "archived_at": now.Add(-3 * time.Hour)},
	})
	_, _ = db.Collection(proposalsCollection).InsertMany(ctx, []any{
		bson.M{"_id": "pr-1", "namespace": nil, "status": "PENDING"},
		bson.M{"_id": "pr-bt", "namespace": "backtest:s1", "status": "PENDING"},
	})
	// Scraper runs: facebook AUTH_REQUIRED (100 posts), news healthy (200 posts in last 24h, 150 prev 24h).
	_, _ = db.Collection(scraperRunsCollection).InsertMany(ctx, []any{
		bson.M{"_id": "sc-fb", "source": "facebook", "status": "COMPLETED", "health_status": "AUTH_REQUIRED", "requested_at": now.Add(-1 * time.Hour), "updated_at": now, "counts": bson.M{"items_published": int64(100)}},
		bson.M{"_id": "sc-news", "source": "news", "status": "COMPLETED", "health_status": "HEALTHY", "requested_at": now.Add(-2 * time.Hour), "updated_at": now, "counts": bson.M{"items_published": int64(200)}},
		bson.M{"_id": "sc-news-prev", "source": "news", "status": "COMPLETED", "health_status": "HEALTHY", "requested_at": now.Add(-30 * time.Hour), "updated_at": now.Add(-30 * time.Hour), "counts": bson.M{"items_published": int64(150)}},
	})
	// Backup run failed.
	_, _ = db.Collection(backupRunsCollection).InsertOne(ctx, bson.M{
		"_id": "bk-1", "status": "FAILED", "created_at": now, "updated_at": now, "error": bson.M{"code": "RCLONE", "message": "Drive token expired"},
	})

	digest, err := repo.BuildDigest(ctx, now)
	if err != nil {
		t.Fatal(err)
	}
	if digest.LatestRunID != "live-fail" || digest.ActiveTopics != 1 || digest.OpenTrends != 1 || digest.FallingTrends != 1 || digest.TopTrends[0].Posts24h != 41 {
		t.Fatalf("unexpected digest summary: %+v", digest)
	}
	if digest.ActiveKeywords != 1 || digest.ActivatedKeywords24h != 1 || digest.ArchivedKeywords24h != 1 || digest.PendingProposals != 1 {
		t.Fatalf("unexpected keyword/proposal counts: %+v", digest)
	}
	if digest.PostsLast24h != 300 || digest.PostsPrev24h != 150 || len(digest.Scrapers) != 2 || digest.Scrapers[0].Source != "facebook" || digest.Scrapers[0].LatestHealth != "AUTH_REQUIRED" {
		t.Fatalf("unexpected scraper digest: %+v", digest)
	}
	if digest.LatestBackupStatus != "FAILED" {
		t.Fatalf("expected latest backup status FAILED, got %q", digest.LatestBackupStatus)
	}

	if alert, err := repo.GetPipelineFailure(ctx, "bt-fail"); err != nil || alert != nil {
		t.Fatalf("expected backtest failure to be ignored, got alert=%+v err=%v", alert, err)
	}
	if alert, err := repo.GetPipelineFailure(ctx, "live-fail"); err != nil || alert == nil || alert.FailedStep != "ANALYZE_TOPICS" {
		t.Fatalf("unexpected live pipeline failure: alert=%+v err=%v", alert, err)
	}
	if alert, err := repo.GetScraperFailure(ctx, "sc-fb"); err != nil || alert == nil || alert.Status != "AUTH_REQUIRED" {
		t.Fatalf("unexpected scraper auth failure: alert=%+v err=%v", alert, err)
	}
	if alert, err := repo.GetScraperFailure(ctx, "sc-news"); err != nil || alert != nil {
		t.Fatalf("expected healthy scraper to return nil, got alert=%+v err=%v", alert, err)
	}
	if alert, err := repo.GetBackupFailure(ctx, "bk-1"); err != nil || alert == nil || alert.ErrorCode != "RCLONE" {
		t.Fatalf("unexpected backup failure: alert=%+v err=%v", alert, err)
	}
	open, err := repo.ListOpenTrends(ctx)
	if err != nil || len(open) != 1 || open[0].Title != "Concert HN" || open[0].Summary != "Hot" {
		t.Fatalf("unexpected open trends: %+v, err=%v", open, err)
	}
	cooled, err := repo.ListCooledTrends(ctx, []string{"tr-1", "tr-end", "tr-hidden", "tr-bt"})
	if err != nil || len(cooled) != 1 || cooled[0].ID != "tr-end" || cooled[0].PeakPosts != 50 {
		t.Fatalf("unexpected cooled trends: %+v, err=%v", cooled, err)
	}
}
