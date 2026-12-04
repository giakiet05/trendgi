package proposalmongo

import (
	"context"
	"errors"
	"fmt"
	"os"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/proposal/model"
	scrapermodel "github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// newRepository returns a repository on an isolated database.
func newRepository(t *testing.T) (*Repository, *mongo.Database) {
	t.Helper()
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatalf("connect: %v", err)
	}
	database := client.Database(fmt.Sprintf("keyword_proposals_test_%d", time.Now().UnixNano()))
	t.Cleanup(func() {
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		if err := database.Drop(ctx); err != nil {
			t.Errorf("drop database: %v", err)
		}
		if err := client.Disconnect(ctx); err != nil {
			t.Errorf("disconnect: %v", err)
		}
	})
	repository, err := NewRepository(database)
	if err != nil {
		t.Fatal(err)
	}
	return repository, database
}

func TestRepositoryListAndDecide(t *testing.T) {
	repository, database := newRepository(t)
	ctx := context.Background()
	start := time.Date(2026, 11, 15, 7, 0, 0, 0, time.UTC)
	for index, status := range []string{"PENDING", "PENDING", "REJECTED"} {
		_, err := database.Collection(Collection).InsertOne(ctx, bson.M{"_id": fmt.Sprintf("p%d", index), "topic_id": "t", "query": fmt.Sprintf("q%d", index),
			"status": status, "topic_name": nil, "coherence": "COHERENT", "created_by_run_id": "r", "created_at": start.Add(time.Duration(index) * time.Minute), "revision": int32(0)})
		if err != nil {
			t.Fatal(err)
		}
	}
	// A backtest proposal is listed only under its own namespace (ADR-0038).
	if _, err := database.Collection(Collection).InsertOne(ctx, bson.M{"_id": "bt", "topic_id": "t", "query": "qbt", "status": "PENDING",
		"coherence": "COHERENT", "created_by_run_id": "r", "namespace": "bt-series", "created_at": start, "revision": int32(0)}); err != nil {
		t.Fatal(err)
	}
	series, err := repository.List(ctx, model.ListOptions{Namespace: "bt-series", PageNumber: 1, PageSize: 10})
	if err != nil || series.TotalItems != 1 || series.Items[0].Namespace == nil || *series.Items[0].Namespace != "bt-series" {
		t.Fatalf("series page: %+v %v", series, err)
	}
	if pending, err := repository.PendingProposals(ctx); err != nil || len(pending) != 2 {
		t.Fatalf("pending for the sweep must be live only: %+v %v", pending, err)
	}
	page, err := repository.List(ctx, model.ListOptions{Status: model.StatusPending, PageNumber: 1, PageSize: 10})
	if err != nil || page.TotalItems != 2 || page.Items[0].ID != "p1" || page.Items[0].TopicName != "" {
		t.Fatalf("pending page: %+v %v", page, err)
	}
	decision := model.Decision{Status: model.StatusApproved, DecidedAt: start.Add(time.Hour),
		Keywords: []model.LinkedKeyword{{Source: scrapermodel.SourceThreads, KeywordID: "k", Created: true}}}
	decided, err := repository.Decide(ctx, "p0", 0, decision)
	if err != nil || decided.Status != model.StatusApproved || decided.Revision != 1 || len(decided.Keywords) != 1 || !decided.DecidedAt.Equal(start.Add(time.Hour)) {
		t.Fatalf("decide: %+v %v", decided, err)
	}
	// A second writer with the old revision loses and sees the stored decision.
	current, err := repository.Decide(ctx, "p0", 0, model.Decision{Status: model.StatusRejected, DecidedAt: start})
	if !errors.Is(err, model.ErrDecisionConflict) || current.Status != model.StatusApproved {
		t.Fatalf("stale decide: %+v %v", current, err)
	}
	if _, err := repository.Decide(ctx, "p2", 0, decision); !errors.Is(err, model.ErrDecisionConflict) {
		t.Fatalf("deciding a rejected proposal: %v", err)
	}
	if _, err := repository.Decide(ctx, "missing", 0, decision); !errors.Is(err, model.ErrProposalNotFound) {
		t.Fatalf("missing proposal: %v", err)
	}
	if _, err := repository.FindByID(ctx, "missing"); !errors.Is(err, model.ErrProposalNotFound) {
		t.Fatalf("find missing: %v", err)
	}
}
