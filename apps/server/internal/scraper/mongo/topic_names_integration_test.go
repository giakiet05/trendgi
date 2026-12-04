package scrapermongo

import (
	"context"
	"testing"

	"go.mongodb.org/mongo-driver/v2/bson"
)

// TestTopicNamesPicksDisplayName checks the override, analysis and keyword-name order and that backtest
// topics (with a namespace) and missing topics are not returned.
func TestTopicNamesPicksDisplayName(t *testing.T) {
	_, collection := newIntegrationRepository(t)
	database := collection.Database()
	ctx := context.Background()
	if _, err := database.Collection(topicsCollection).InsertMany(ctx, []any{
		bson.M{"_id": "override", "name": "kw", "name_override": "Giá vàng", "analysis": bson.M{"name": "LLM"}, "namespace": nil},
		bson.M{"_id": "analyzed", "name": "kw", "analysis": bson.M{"name": "Bão Yagi"}, "namespace": nil},
		bson.M{"_id": "plain", "name": "bão_lũ_miền_trung", "namespace": nil},
		bson.M{"_id": "backtest", "name": "kw", "namespace": "series-1"},
	}); err != nil {
		t.Fatal(err)
	}
	reader, err := NewTopicNames(database)
	if err != nil {
		t.Fatal(err)
	}
	names, err := reader.TopicNames(ctx, []string{"override", "analyzed", "plain", "backtest", "missing"})
	if err != nil {
		t.Fatal(err)
	}
	want := map[string]string{"override": "Giá vàng", "analyzed": "Bão Yagi", "plain": "bão_lũ_miền_trung"}
	if len(names) != len(want) {
		t.Fatalf("names = %v, want %v", names, want)
	}
	for id, name := range want {
		if names[id] != name {
			t.Fatalf("names[%q] = %q, want %q", id, names[id], name)
		}
	}
}
