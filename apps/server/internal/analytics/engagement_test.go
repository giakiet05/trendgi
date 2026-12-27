package analytics

import (
	"encoding/json"
	"slices"
	"testing"

	"go.mongodb.org/mongo-driver/v2/bson"
)

// TestEngagementSummaryMapsStoredFieldsAndResolvesTopItems verifies that stored engagement aggregates
// decode from BSON, keep missing platform metrics as nil (not 0), resolve top document IDs to unique
// content item IDs, and serialize nil engagement as JSON null.
func TestEngagementSummaryMapsStoredFieldsAndResolvesTopItems(t *testing.T) {
	raw, err := bson.Marshal(bson.M{
		"engagement": bson.M{
			"views_total":        int64(160000),
			"interactions_total": int64(755),
			"posts_total":        int64(7),
			"posts_with_metrics": int64(6),
			"by_source": bson.M{
				"tiktok": bson.M{"posts": int64(2), "posts_with_metrics": int64(2), "views": int64(140000), "interactions": int64(200)},
				"news":   bson.M{"posts": int64(1), "posts_with_metrics": int64(0), "views": nil, "interactions": nil},
			},
			"top_document_ids": []string{"doc-1", "doc-2", "doc-1", "doc-missing"},
		},
	})
	if err != nil {
		t.Fatalf("marshal stored topic: %v", err)
	}
	var stored storedTopic
	if err := bson.Unmarshal(raw, &stored); err != nil {
		t.Fatalf("unmarshal stored topic: %v", err)
	}
	itemOf := map[string]string{"doc-1": "item-a", "doc-2": "item-b"}
	got := engagementSummary(stored.Engagement, itemOf)
	if got == nil {
		t.Fatalf("engagementSummary returned nil")
	}
	if got.ViewsTotal == nil || *got.ViewsTotal != 160000 {
		t.Fatalf("views_total = %v, want 160000", got.ViewsTotal)
	}
	if got.InteractionsTotal == nil || *got.InteractionsTotal != 755 {
		t.Fatalf("interactions_total = %v, want 755", got.InteractionsTotal)
	}
	if got.PostsTotal != 7 || got.PostsWithMetrics != 6 {
		t.Fatalf("posts = %d/%d, want 6/7", got.PostsWithMetrics, got.PostsTotal)
	}
	news, ok := got.BySource["news"]
	if !ok || news.Views != nil || news.Interactions != nil || news.Posts != 1 || news.PostsWithMetrics != 0 {
		t.Fatalf("news source engagement = %+v (ok=%v), want posts=1, metrics=0, nil views/interactions", news, ok)
	}
	if !slices.Equal(got.TopItemIDs, []string{"item-a", "item-b"}) {
		t.Fatalf("top_item_ids = %v, want [item-a item-b]", got.TopItemIDs)
	}

	encoded, err := json.Marshal(Topic{Engagement: engagementSummary(nil, itemOf)})
	if err != nil {
		t.Fatalf("marshal topic: %v", err)
	}
	var view map[string]any
	if err := json.Unmarshal(encoded, &view); err != nil {
		t.Fatalf("unmarshal topic view: %v", err)
	}
	if value, ok := view["engagement"]; !ok || value != nil {
		t.Fatalf("engagement = %v (present %v), want null", value, ok)
	}
}
