package pipelinemongo

import (
	"context"
	"encoding/json"
	"testing"

	"go.mongodb.org/mongo-driver/v2/bson"
)

// TestClusterMapProjectionsAgainstMongo preserves both coordinate layouts in the public response.
func TestClusterMapProjectionsAgainstMongo(t *testing.T) {
	db := devToolsDatabase(t)
	insert(t, db, "pipeline_runs", bson.M{"_id": "run"})
	insert(t, db, "run_cluster_maps", bson.M{
		"_id": "run", "run_id": "run", "projection": "umap_2d", "projections": bson.A{"pca_2d", "umap_2d"},
		"points": bson.A{bson.M{"document_id": "d", "label": 7, "coarse_label": 3, "carved": true, "x": 0.2, "y": 0.4,
			"positions": bson.M{"pca_2d": bson.M{"x": -0.3, "y": -0.6}, "umap_2d": bson.M{"x": 0.2, "y": 0.4}}}},
	})
	repo, err := NewDocumentRepository(db)
	if err != nil {
		t.Fatal(err)
	}
	result, err := repo.GetClusterMap(context.Background(), "run")
	if err != nil {
		t.Fatal(err)
	}
	if len(result.Projections) != 2 || result.Points[0].Positions["pca_2d"].X != -0.3 || result.Points[0].Positions["umap_2d"].Y != 0.4 {
		t.Fatalf("projection coordinates lost: %+v", result)
	}
	encoded, err := json.Marshal(result)
	if err != nil {
		t.Fatal(err)
	}
	var response map[string]any
	if err := json.Unmarshal(encoded, &response); err != nil {
		t.Fatal(err)
	}
	point := response["points"].([]any)[0].(map[string]any)
	if point["label"] != float64(7) || point["coarse_label"] != float64(3) || point["carved"] != true || point["positions"] == nil {
		t.Fatalf("point metadata changed: %s", encoded)
	}
}
