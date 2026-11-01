package main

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

// TestBootstrapRejectsInvalidConfig verifies startup failure before any Mongo I/O.
func TestBootstrapRejectsInvalidConfig(t *testing.T) {
	t.Setenv("APP_ENV", "invalid")
	if run() != 1 {
		t.Fatal("expected invalid bootstrap configuration to fail")
	}
}

// TestBootstrapIndexRerun verifies the command creates a unique index idempotently.
func TestBootstrapIndexRerun(t *testing.T) {
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	databaseName := fmt.Sprintf("trend_bootstrap_test_%d", time.Now().UnixNano())
	t.Setenv("APP_ENV", "test")
	t.Setenv("MONGODB_URI", uri)
	t.Setenv("MONGODB_DATABASE", databaseName)
	for index := 0; index < 2; index++ {
		if run() != 0 {
			t.Fatal("bootstrap failed")
		}
	}
	client, err := mongo.Connect(options.Client().ApplyURI(uri).SetTimeout(5 * time.Second))
	if err != nil {
		t.Fatal(err)
	}
	database := client.Database(databaseName)
	t.Cleanup(func() {
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		if err := database.Drop(ctx); err != nil {
			t.Error(err)
		}
		if err := client.Disconnect(ctx); err != nil {
			t.Error(err)
		}
	})
	collection := database.Collection("scraper_seed_channels")
	count, err := collection.CountDocuments(context.Background(), bson.M{})
	if err != nil || count != 0 {
		t.Fatalf("bootstrap must not seed records: %d %v", count, err)
	}
	for index := 0; index < 2; index++ {
		_, err := collection.InsertOne(context.Background(), bson.M{"_id": index, "source": "threads", "target_key": "same"})
		if index == 0 && err != nil {
			t.Fatal(err)
		}
		if index == 1 && !mongo.IsDuplicateKeyError(err) {
			t.Fatalf("unique index missing: %v", err)
		}
	}
	keywords := database.Collection("scraper_keywords")
	count, err = keywords.CountDocuments(context.Background(), bson.M{})
	if err != nil || count != 0 {
		t.Fatalf("bootstrap must not seed keywords: %d %v", count, err)
	}
	for index := 0; index < 2; index++ {
		_, err := keywords.InsertOne(context.Background(), bson.M{"_id": index, "source": "threads", "query": "same"})
		if index == 0 && err != nil {
			t.Fatal(err)
		}
		if index == 1 && !mongo.IsDuplicateKeyError(err) {
			t.Fatalf("keyword unique index missing: %v", err)
		}
	}
}
