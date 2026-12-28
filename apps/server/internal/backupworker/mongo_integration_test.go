package backupworker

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

// TestProtectedMediaKeysFollowOpenTrends checks that only images shown by topics with an open trend are kept.
func TestProtectedMediaKeysFollowOpenTrends(t *testing.T) {
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	ctx := context.Background()
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatal(err)
	}
	database := client.Database(fmt.Sprintf("backupworker_test_%d", time.Now().UnixNano()))
	t.Cleanup(func() { _ = database.Drop(ctx); _ = client.Disconnect(ctx) })
	insert := func(collection string, documents ...any) {
		t.Helper()
		if _, err := database.Collection(collection).InsertMany(ctx, documents); err != nil {
			t.Fatal(err)
		}
	}
	insert("trends", bson.M{"_id": "open", "topic_id": "hot", "status": "FALLING"}, bson.M{"_id": "closed", "topic_id": "cold", "status": "ENDED"})
	insert("topics",
		bson.M{"_id": "hot", "representative_document_ids": bson.A{"d1"}, "analysis": bson.M{"selected_posts": bson.A{bson.M{"document_id": "d2"}}},
			"facets": bson.A{bson.M{"id": "f", "representative_document_ids": bson.A{"d4"}}}},
		bson.M{"_id": "cold", "representative_document_ids": bson.A{"d3"}})
	for i := 1; i <= 4; i++ {
		insert("item_documents", bson.M{"_id": fmt.Sprintf("d%d", i), "content_item_id": fmt.Sprintf("i%d", i)})
		insert("item_observations", bson.M{"content_item_id": fmt.Sprintf("i%d", i),
			"content": bson.M{"media": bson.A{bson.M{"storage": bson.M{"object_key": fmt.Sprintf("k%d", i)}}, bson.M{"storage": nil}}}})
	}
	store, err := NewMongoStore(database)
	if err != nil {
		t.Fatal(err)
	}
	keys, err := store.ProtectedMediaKeys(ctx)
	if err != nil || len(keys) != 3 || !keys["k1"] || !keys["k2"] || !keys["k4"] {
		t.Fatalf("keys = %v, %v", keys, err)
	}
}
