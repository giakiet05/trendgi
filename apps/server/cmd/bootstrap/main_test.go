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
	// Sign-in settings are required outside dev mode; the bootstrap test needs none of them.
	t.Setenv("APP_MODE", "dev")
	t.Setenv("AUTH_MODE", "off")
	t.Setenv("MONGODB_URI", uri)
	t.Setenv("MONGODB_DATABASE", databaseName)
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
	// An operator-edited configuration must survive bootstrap untouched.
	configs := database.Collection("scraper_configs")
	if _, err := configs.InsertOne(context.Background(), bson.M{"_id": "threads", "is_enabled": false, "revision": int64(7)}); err != nil {
		t.Fatal(err)
	}
	for index := 0; index < 2; index++ {
		if run() != 0 {
			t.Fatal("bootstrap failed")
		}
	}
	assertDefaultConfigs(t, configs)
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

// assertDefaultConfigs checks that bootstrap created every missing source configuration once and kept the
// pre-existing threads configuration as it was.
func assertDefaultConfigs(t *testing.T, configs *mongo.Collection) {
	t.Helper()
	count, err := configs.CountDocuments(context.Background(), bson.M{})
	if err != nil || count != 5 {
		t.Fatalf("expected one configuration per source: %d %v", count, err)
	}
	var threads bson.M
	if err := configs.FindOne(context.Background(), bson.M{"_id": "threads"}).Decode(&threads); err != nil {
		t.Fatal(err)
	}
	if threads["revision"] != int64(7) || threads["is_enabled"] != false || threads["schedule"] != nil {
		t.Fatalf("existing configuration was modified: %v", threads)
	}
	var facebook struct {
		IsEnabled bool  `bson:"is_enabled"`
		Revision  int64 `bson:"revision"`
		Schedule  struct {
			IsEnabled       bool   `bson:"is_enabled"`
			Timezone        string `bson:"timezone"`
			IntervalMinutes int    `bson:"interval_minutes"`
		} `bson:"schedule"`
		RuntimeOverrides bson.M `bson:"runtime_overrides"`
	}
	if err := configs.FindOne(context.Background(), bson.M{"_id": "facebook"}).Decode(&facebook); err != nil {
		t.Fatal(err)
	}
	if !facebook.IsEnabled || facebook.Revision != 1 || facebook.Schedule.IsEnabled || facebook.Schedule.Timezone != "Asia/Ho_Chi_Minh" ||
		facebook.Schedule.IntervalMinutes != 360 || len(facebook.RuntimeOverrides) != 0 {
		t.Fatalf("unexpected default facebook configuration: %+v", facebook)
	}
}
