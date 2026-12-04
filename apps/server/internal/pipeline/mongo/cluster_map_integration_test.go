package pipelinemongo

import (
	"context"
	"errors"
	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"go.mongodb.org/mongo-driver/v2/bson"
	"testing"
	"time"
)

// TestClusterMapAgainstMongo verifies BSON decoding, split ownership and open-trend enrichment.
func TestClusterMapAgainstMongo(t *testing.T) {
	db := devToolsDatabase(t)
	repo, err := NewDocumentRepository(db)
	if err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	at := time.Date(2026, 11, 3, 5, 0, 0, 0, time.UTC)
	finished := time.Date(2026, 12, 3, 8, 0, 0, 0, time.UTC)
	insert(t, db, "pipeline_runs", bson.M{"_id": "run", "evaluated_at": at, "finished_at": finished, "steps": bson.A{bson.M{"name": "MATCH_TOPICS", "status": "COMPLETED"}, bson.M{"name": "ANALYZE_TOPICS", "status": "COMPLETED"}, bson.M{"name": "EVALUATE_TRENDS", "status": "COMPLETED"}}})
	if _, err := repo.GetClusterMap(ctx, "missing"); !errors.Is(err, model.ErrClusterMapNotFound) {
		t.Fatalf("missing map: %v", err)
	}
	insert(t, db, "run_cluster_maps", bson.M{"_id": "run", "run_id": "run", "clusters": bson.A{bson.M{"label": 0, "size": 2, "keywords": bson.A{bson.M{"term": "run keyword", "weight": 1}}}, bson.M{"label": 1, "size": 1}}, "points": bson.A{bson.M{"document_id": "d1", "label": 0, "coarse_label": 0, "x": 0.4, "y": -0.2}}})
	insert(t, db, "run_documents", bson.M{"_id": "run:d1", "run_id": "run", "cluster_label": 0}, bson.M{"_id": "run:d2", "run_id": "run", "cluster_label": 0}, bson.M{"_id": "run:d3", "run_id": "run", "cluster_label": 1})
	insert(t, db, "topic_assignments", bson.M{"_id": "run:d1", "run_id": "run", "topic_id": "t1"}, bson.M{"_id": "run:d2", "run_id": "run", "topic_id": "t2"}, bson.M{"_id": "run:d3", "run_id": "run", "topic_id": "t1"})
	insert(t, db, "topics", bson.M{"_id": "t1", "name": "ECCO", "name_override": "Future manual name"}, bson.M{"_id": "t2", "name": "Labour"})
	insert(t, db, "trends", bson.M{"_id": "closed", "topic_id": "t1", "status": "ENDED"}, bson.M{"_id": "open", "topic_id": "t1", "status": "RISING"})
	insert(t, db, "topic_analyses",
		bson.M{"_id": "prior", "topic_id": "t1", "run_id": "prior-run", "name": "Factory closure", "coherence": "COHERENT", "scope": "EVENT", "evaluated_at": at.Add(-time.Hour), "analyzed_at": finished.Add(-time.Hour)},
		bson.M{"_id": "future", "topic_id": "t1", "run_id": "future-run", "name": "Future analysis name", "evaluated_at": at.Add(time.Hour), "analyzed_at": finished.Add(-time.Minute)},
		bson.M{"_id": "late", "topic_id": "t1", "run_id": "late-run", "name": "Late retroactive analysis", "evaluated_at": at, "analyzed_at": finished.Add(time.Hour)})
	insert(t, db, "trend_observations", bson.M{"_id": "run:open", "run_id": "run", "topic_id": "t1", "trend_id": "open", "status": "RISING"}, bson.M{"_id": "future:open", "run_id": "future-run", "topic_id": "t1", "trend_id": "open", "status": "ENDED"})
	result, err := repo.GetClusterMap(ctx, "run")
	if err != nil {
		t.Fatal(err)
	}
	if len(result.Clusters[0].Topics) != 2 || result.Clusters[0].TopicID != "" {
		t.Fatalf("split cluster assigned a false single owner: %+v", result.Clusters[0])
	}
	cluster := result.Clusters[1]
	if cluster.TopicID != "t1" || cluster.TopicName != "Factory closure" || cluster.TrendID != "open" || cluster.TrendState != "RISING" {
		t.Fatalf("enrichment: %+v", cluster)
	}
	if result.MetadataBasis != "run" || result.Clusters[1].Topics[0].AnalysisRunID != "prior-run" || result.Clusters[1].Topics[0].Coherence != "COHERENT" {
		t.Fatalf("historical metadata: %+v", result)
	}
	if result.Clusters[0].Topics[1].TopicName != "run keyword" || result.Clusters[0].Topics[1].NameSource != "keywords" {
		t.Fatalf("missing history must not use current topic name: %+v", result.Clusters[0].Topics)
	}
	if result.Points[0].CoarseLabel == nil || *result.Points[0].CoarseLabel != 0 {
		t.Fatal("macro label zero was lost")
	}
}

// TestClusterMapProgressDoesNotLeakLaterMetadata checks incomplete pipeline phases and missing history.
func TestClusterMapProgressDoesNotLeakLaterMetadata(t *testing.T) {
	db := devToolsDatabase(t)
	ctx := context.Background()
	at := time.Now().UTC()
	insert(t, db, "pipeline_runs", bson.M{"_id": "run", "evaluated_at": at, "steps": bson.A{bson.M{"name": "MATCH_TOPICS", "status": "COMPLETED"}, bson.M{"name": "ANALYZE_TOPICS", "status": "RUNNING"}}})
	insert(t, db, "run_cluster_maps", bson.M{"_id": "run", "run_id": "run", "clusters": bson.A{bson.M{"label": 0, "keywords": bson.A{bson.M{"term": "keyword", "weight": 1}}}}, "points": bson.A{}})
	insert(t, db, "run_documents", bson.M{"_id": "run:d", "run_id": "run", "cluster_label": 0})
	insert(t, db, "topic_assignments", bson.M{"_id": "run:d", "topic_id": "topic"})
	insert(t, db, "topic_analyses", bson.M{"_id": "analysis", "topic_id": "topic", "name": "Should not leak", "evaluated_at": at})
	repo, err := NewDocumentRepository(db)
	if err != nil {
		t.Fatal(err)
	}
	result, err := repo.GetClusterMap(ctx, "run")
	if err != nil {
		t.Fatal(err)
	}
	if result.AnalysisStatus != "RUNNING" || result.TrendsStatus != "PENDING" || result.Clusters[0].Topics[0].TopicName != "keyword" || result.Clusters[0].Topics[0].TrendID != "" {
		t.Fatalf("progress leak: %+v", result)
	}
}
