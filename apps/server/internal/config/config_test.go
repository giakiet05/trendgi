package config

import (
	"strings"
	"testing"
	"time"
)

// TestLoadDefaults verifies the complete default server configuration.
func TestLoadDefaults(t *testing.T) {
	t.Parallel()

	cfg, err := load(mapLookup(requiredMongoValues()))
	if err != nil {
		t.Fatalf("load default configuration: %v", err)
	}

	if cfg.Environment != EnvironmentDevelopment {
		t.Fatalf("expected development environment, got %q", cfg.Environment)
	}
	if cfg.Mode != ModeProduction {
		t.Fatalf("expected production mode by default, got %q", cfg.Mode)
	}
	if cfg.BacktestEnabled {
		t.Fatalf("expected backtest disabled by default in production mode")
	}
	prodWithBacktest := requiredMongoValues()
	prodWithBacktest[envBacktestEnabled] = "true"
	cfgBT, err := load(mapLookup(prodWithBacktest))
	if err != nil || cfgBT.Mode != ModeProduction || !cfgBT.BacktestEnabled {
		t.Fatalf("expected production mode with backtest enabled, got cfg=%+v err=%v", cfgBT, err)
	}
	if cfg.Version != "dev" {
		t.Fatalf("expected version dev by default, got %q", cfg.Version)
	}
	if cfg.HTTP.Port != 8080 {
		t.Fatalf("expected port 8080, got %d", cfg.HTTP.Port)
	}
	if cfg.HTTP.ReadHeaderTimeout != 5*time.Second {
		t.Fatalf("expected read header timeout 5s, got %s", cfg.HTTP.ReadHeaderTimeout)
	}
	if cfg.HTTP.IdleTimeout != 60*time.Second {
		t.Fatalf("expected idle timeout 60s, got %s", cfg.HTTP.IdleTimeout)
	}
	if cfg.HTTP.ShutdownTimeout != 10*time.Second {
		t.Fatalf("expected shutdown timeout 10s, got %s", cfg.HTTP.ShutdownTimeout)
	}
	if cfg.HTTP.ReadinessTimeout != 2*time.Second {
		t.Fatalf("expected readiness timeout 2s, got %s", cfg.HTTP.ReadinessTimeout)
	}
	if cfg.MongoDB.URI != "mongodb://mongodb:27017" {
		t.Fatalf("expected MongoDB URI, got %q", cfg.MongoDB.URI)
	}
	if cfg.MongoDB.Database != "trend_detection" {
		t.Fatalf("expected MongoDB database, got %q", cfg.MongoDB.Database)
	}
	if cfg.MongoDB.ConnectTimeout != 5*time.Second || cfg.MongoDB.OperationTimeout != 5*time.Second {
		t.Fatalf("unexpected MongoDB timeouts: %#v", cfg.MongoDB)
	}
	if cfg.MongoDB.MaxPoolSize != 20 {
		t.Fatalf("expected MongoDB pool size 20, got %d", cfg.MongoDB.MaxPoolSize)
	}
}

// TestLoadOverrides verifies valid environment overrides and normalization.
func TestLoadOverrides(t *testing.T) {
	t.Parallel()

	values := requiredMongoValues()
	values[envAppEnvironment] = " Production "
	values[envAppMode] = " Dev "
	values[envAppVersion] = " v0.8.0 "
	values[envHTTPPort] = "9090"
	values[envReadHeaderTimeout] = "3s"
	values[envIdleTimeout] = "45s"
	values[envShutdownTimeout] = "7s"
	values[envReadinessTimeout] = "1500ms"
	values[envMongoDBConnect] = "2s"
	values[envMongoDBOperation] = "3s"
	values[envMongoDBMaxPoolSize] = "40"

	cfg, err := load(mapLookup(values))
	if err != nil {
		t.Fatalf("load overridden configuration: %v", err)
	}

	if cfg.Mode != ModeDev {
		t.Fatalf("expected dev mode, got %q", cfg.Mode)
	}
	if !cfg.BacktestEnabled {
		t.Fatalf("expected backtest enabled by default in dev mode")
	}
	if cfg.Version != "v0.8.0" {
		t.Fatalf("expected version v0.8.0, got %q", cfg.Version)
	}
	if cfg.Environment != EnvironmentProduction {
		t.Fatalf("expected production environment, got %q", cfg.Environment)
	}
	if cfg.HTTP.Port != 9090 {
		t.Fatalf("expected port 9090, got %d", cfg.HTTP.Port)
	}
	if cfg.HTTP.ReadinessTimeout != 1500*time.Millisecond {
		t.Fatalf("expected readiness timeout 1.5s, got %s", cfg.HTTP.ReadinessTimeout)
	}
	if cfg.MongoDB.ConnectTimeout != 2*time.Second || cfg.MongoDB.OperationTimeout != 3*time.Second {
		t.Fatalf("unexpected MongoDB timeouts: %#v", cfg.MongoDB)
	}
	if cfg.MongoDB.MaxPoolSize != 40 {
		t.Fatalf("expected MongoDB pool size 40, got %d", cfg.MongoDB.MaxPoolSize)
	}
}

// TestLoadRejectsInvalidValues verifies startup validation for malformed input.
func TestLoadRejectsInvalidValues(t *testing.T) {
	t.Parallel()

	tests := []struct {
		name        string
		values      map[string]string
		errorSubstr string
	}{
		{
			name:        "environment",
			values:      map[string]string{envAppEnvironment: "staging"},
			errorSubstr: envAppEnvironment,
		},
		{
			name:        "mode",
			values:      map[string]string{envAppMode: "staging"},
			errorSubstr: envAppMode,
		},
		{
			name:        "backtest enabled",
			values:      map[string]string{envBacktestEnabled: "maybe"},
			errorSubstr: envBacktestEnabled,
		},
		{
			name:        "port",
			values:      map[string]string{envHTTPPort: "70000"},
			errorSubstr: envHTTPPort,
		},
		{
			name:        "duration syntax",
			values:      map[string]string{envShutdownTimeout: "soon"},
			errorSubstr: envShutdownTimeout,
		},
		{
			name:        "non-positive duration",
			values:      map[string]string{envReadinessTimeout: "0s"},
			errorSubstr: envReadinessTimeout,
		},
		{
			name:        "missing MongoDB URI",
			values:      map[string]string{envMongoDBURI: ""},
			errorSubstr: envMongoDBURI,
		},
		{
			name:        "missing MongoDB database",
			values:      map[string]string{envMongoDBDatabase: ""},
			errorSubstr: envMongoDBDatabase,
		},
		{
			name:        "MongoDB operation timeout",
			values:      map[string]string{envMongoDBOperation: "0s"},
			errorSubstr: envMongoDBOperation,
		},
		{
			name:        "MongoDB pool size",
			values:      map[string]string{envMongoDBMaxPoolSize: "0"},
			errorSubstr: envMongoDBMaxPoolSize,
		},
	}

	for _, test := range tests {
		test := test
		t.Run(test.name, func(t *testing.T) {
			t.Parallel()

			values := requiredMongoValues()
			for key, value := range test.values {
				values[key] = value
			}

			_, err := load(mapLookup(values))
			if err == nil {
				t.Fatal("expected configuration error")
			}
			if !strings.Contains(err.Error(), test.errorSubstr) {
				t.Fatalf("expected error containing %q, got %q", test.errorSubstr, err)
			}
		})
	}
}

// requiredMongoValues returns the minimum configuration for tests: persistence plus OIDC sign-in.
func requiredMongoValues() map[string]string {
	return map[string]string{
		envMongoDBURI:                "mongodb://mongodb:27017",
		envMongoDBDatabase:           "trend_detection",
		"AUTH_OIDC_CLIENT_ID":        "client",
		"AUTH_OIDC_CLIENT_SECRET":    "secret",
		"AUTH_PUBLIC_URL":            "https://trends.example.org",
		"AUTH_BOOTSTRAP_ADMIN_EMAIL": "admin@example.org",
	}
}

// mapLookup builds an isolated lookup function for configuration tests.
func mapLookup(values map[string]string) lookupFunc {
	return func(key string) (string, bool) {
		value, exists := values[key]
		return value, exists
	}
}
