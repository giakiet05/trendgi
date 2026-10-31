package mongodb

import (
	"context"
	"strings"
	"testing"
	"time"
)

// TestConnectRejectsInvalidConfig verifies fail-fast client configuration.
func TestConnectRejectsInvalidConfig(t *testing.T) {
	t.Parallel()

	valid := Config{
		URI:              "mongodb://mongodb:27017",
		Database:         "trend_detection",
		ConnectTimeout:   time.Second,
		OperationTimeout: time.Second,
		MaxPoolSize:      10,
	}
	tests := []struct {
		name        string
		mutate      func(*Config)
		errorSubstr string
	}{
		{"missing URI", func(config *Config) { config.URI = "" }, "URI"},
		{"missing database", func(config *Config) { config.Database = "" }, "database"},
		{"connect timeout", func(config *Config) { config.ConnectTimeout = 0 }, "connect timeout"},
		{"operation timeout", func(config *Config) { config.OperationTimeout = 0 }, "operation timeout"},
		{"pool size", func(config *Config) { config.MaxPoolSize = 0 }, "pool size"},
	}

	for _, test := range tests {
		test := test
		t.Run(test.name, func(t *testing.T) {
			t.Parallel()

			config := valid
			test.mutate(&config)
			_, err := Connect(config)
			if err == nil {
				t.Fatal("expected configuration error")
			}
			if !strings.Contains(err.Error(), test.errorSubstr) {
				t.Fatalf("expected error containing %q, got %q", test.errorSubstr, err)
			}
		})
	}
}

// TestNilClientLifecycleIsSafe verifies defensive lifecycle behavior.
func TestNilClientLifecycleIsSafe(t *testing.T) {
	t.Parallel()

	var client *Client
	if client.Database() != nil {
		t.Fatal("expected nil database from nil client")
	}
	if err := client.Check(context.Background()); err == nil {
		t.Fatal("expected readiness failure from nil client")
	}
	if err := client.Disconnect(context.Background()); err != nil {
		t.Fatalf("disconnect nil client: %v", err)
	}
}
