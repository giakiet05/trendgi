package config

import (
	"strings"
	"testing"
	"time"
)

// TestLoadDefaults verifies the complete default server configuration.
func TestLoadDefaults(t *testing.T) {
	t.Parallel()

	cfg, err := load(mapLookup(nil))
	if err != nil {
		t.Fatalf("load default configuration: %v", err)
	}

	if cfg.Environment != EnvironmentDevelopment {
		t.Fatalf("expected development environment, got %q", cfg.Environment)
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
}

// TestLoadOverrides verifies valid environment overrides and normalization.
func TestLoadOverrides(t *testing.T) {
	t.Parallel()

	cfg, err := load(mapLookup(map[string]string{
		envAppEnvironment:    " Production ",
		envHTTPPort:          "9090",
		envReadHeaderTimeout: "3s",
		envIdleTimeout:       "45s",
		envShutdownTimeout:   "7s",
		envReadinessTimeout:  "1500ms",
	}))
	if err != nil {
		t.Fatalf("load overridden configuration: %v", err)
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
	}

	for _, test := range tests {
		test := test
		t.Run(test.name, func(t *testing.T) {
			t.Parallel()

			_, err := load(mapLookup(test.values))
			if err == nil {
				t.Fatal("expected configuration error")
			}
			if !strings.Contains(err.Error(), test.errorSubstr) {
				t.Fatalf("expected error containing %q, got %q", test.errorSubstr, err)
			}
		})
	}
}

// mapLookup builds an isolated lookup function for configuration tests.
func mapLookup(values map[string]string) lookupFunc {
	return func(key string) (string, bool) {
		value, exists := values[key]
		return value, exists
	}
}
