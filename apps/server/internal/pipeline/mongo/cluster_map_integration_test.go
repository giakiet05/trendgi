package pipelinemongo

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"go.mongodb.org/mongo-driver/v2/bson"
)

// mapSteps returns stored steps with the given statuses for MATCH_TOPICS, ANALYZE_TOPICS and UPDATE_TRENDS.
func mapSteps(matching, analysis, trends string) bson.A {
	return bson.A{bson.M{"name": "MATCH_TOPICS", "status": matching}, bson.M{"name": "ANALYZE_TOPICS", "status": analysis}, bson.M{"name": "UPDATE_TRENDS", "status": trends}}
}

// TestClusterMapAgainstMongo joins the decision, topic names and the trend state the run itself recorded.
func TestClusterMapAgainstMongo(t *testing.T) {
	db := devToolsDatabase(t)
	repo, err := NewDocumentRepository(db)
	if err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	at := time.Date(2026, 11, 3, 5, 0, 0, 0, time.UTC)
	insert(t, db, "pipeline_runs", bson.M{"_id": "run", "evaluated_at": at, "steps": mapSteps("COMPLETED", "COMPLETED", "COMPLETED")})
	if _, err := repo.GetClusterMap(ctx, "missing"); !errors.Is(err, model.ErrClusterMapNotFound) {
		t.Fatalf("missing map: %v", err)
	}
	insert(t, db, "run_cluster_maps", bson.M{"_id": "run", "run_id": "run", "clusters": bson.A{bson.M{"label": 0, "size": 120}, bson.M{"label": 1, "size": 105}, bson.M{"label": -1, "size": 40}},
		"points": bson.A{bson.M{"document_id": "d1", "label": 0, "x": 0.4, "y": -0.2}}})
	insert(t, db, "run_clusters",
		bson.M{"_id": "run:0", "run_id": "run", "label": 0, "decision": bson.M{"action": "JOINED", "topic_id": "t1", "reason": nil, "one_story": 0.95, "advertising": 0.02,
			"compared": bson.A{bson.M{"topic_id": "t1", "similarity": 0.8, "cluster_share": 0.9, "topic_share": 0.7, "same": 0.93}, bson.M{"topic_id": "t2", "similarity": 0.4, "cluster_share": 0.0, "topic_share": 0.0, "same": 0.01}}}},
		bson.M{"_id": "run:1", "run_id": "run", "label": 1, "decision": bson.M{"action": "DROPPED", "topic_id": nil, "reason": "ADVERTISING", "one_story": 0.9, "advertising": 0.97}},
		bson.M{"_id": "other:1", "run_id": "other", "label": 1, "decision": bson.M{"action": "CREATED", "topic_id": "t2"}})
	insert(t, db, "topics", bson.M{"_id": "t1", "name": "Factory closure", "name_override": "ECCO closes its factory"}, bson.M{"_id": "t2", "name": "Labour"})
	insert(t, db, "topic_observations", bson.M{"_id": "run:t1", "run_id": "run", "topic_id": "t1", "trend_id": "open", "trend_status": "RISING"},
		bson.M{"_id": "later:t1", "run_id": "later", "topic_id": "t1", "trend_id": "open", "trend_status": "ENDED"})
	result, err := repo.GetClusterMap(ctx, "run")
	if err != nil {
		t.Fatal(err)
	}
	joined, dropped, outliers := result.Clusters[0], result.Clusters[1], result.Clusters[2]
	if joined.Decision == nil || joined.Decision.Action != "JOINED" || joined.TopicName != "ECCO closes its factory" || joined.TrendID != "open" || joined.TrendState != "RISING" {
		t.Fatalf("joined cluster: %+v", joined)
	}
	if compared := joined.Decision.Compared; len(compared) != 2 || compared[1].TopicName != "Labour" || compared[0].Same == nil || *compared[0].Same != 0.93 {
		t.Fatalf("compared topics: %+v", compared)
	}
	if dropped.Decision == nil || dropped.Decision.Reason == nil || *dropped.Decision.Reason != "ADVERTISING" || dropped.TopicName != "" || dropped.Decision.Compared == nil {
		t.Fatalf("dropped cluster: %+v", dropped)
	}
	if outliers.Decision != nil || result.TrendsStatus != "COMPLETED" || !result.EvaluatedAt.Equal(at) {
		t.Fatalf("map: %+v", result)
	}
}

// TestClusterMapWaitsForItsSteps shows no decision before MATCH_TOPICS and no trend before UPDATE_TRENDS completed.
func TestClusterMapWaitsForItsSteps(t *testing.T) {
	db := devToolsDatabase(t)
	ctx := context.Background()
	repo, err := NewDocumentRepository(db)
	if err != nil {
		t.Fatal(err)
	}
	insert(t, db, "topics", bson.M{"_id": "t1", "name": "Topic"})
	for run, steps := range map[string]bson.A{"matching": mapSteps("RUNNING", "PENDING", "PENDING"), "updating": mapSteps("COMPLETED", "COMPLETED", "RUNNING")} {
		insert(t, db, "pipeline_runs", bson.M{"_id": run, "command_id": run, "steps": steps})
		insert(t, db, "run_cluster_maps", bson.M{"_id": run, "run_id": run, "clusters": bson.A{bson.M{"label": 0}}, "points": bson.A{}})
		insert(t, db, "run_clusters", bson.M{"_id": run + ":0", "run_id": run, "label": 0, "decision": bson.M{"action": "CREATED", "topic_id": "t1"}})
		insert(t, db, "topic_observations", bson.M{"_id": run + ":t1", "run_id": run, "topic_id": "t1", "trend_id": "tr", "trend_status": "RISING"})
	}
	if result, err := repo.GetClusterMap(ctx, "matching"); err != nil || result.Clusters[0].Decision != nil {
		t.Fatalf("matching: %+v %v", result, err)
	}
	if result, err := repo.GetClusterMap(ctx, "updating"); err != nil || result.Clusters[0].TopicName != "Topic" || result.Clusters[0].TrendID != "" {
		t.Fatalf("updating: %+v %v", result, err)
	}
}
