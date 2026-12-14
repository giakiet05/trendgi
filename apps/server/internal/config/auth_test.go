package config

import (
	"strings"
	"testing"
	"time"
)

// TestLoadAuth verifies sign-in settings, their defaults and the dev-only off mode.
func TestLoadAuth(t *testing.T) {
	t.Parallel()

	cfg, err := loadAuth(mapLookup(requiredMongoValues()), ModeProduction)
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.Mode != AuthModeOIDC || cfg.Issuer != "https://accounts.google.com" || cfg.SessionTTL != 30*24*time.Hour || !cfg.SecureCookies() {
		t.Fatalf("unexpected defaults %+v", cfg)
	}
	if _, err := loadAuth(mapLookup(map[string]string{"AUTH_MODE": "off"}), ModeProduction); err == nil {
		t.Fatal("AUTH_MODE=off must be rejected outside dev mode")
	}
	if off, err := loadAuth(mapLookup(map[string]string{"AUTH_MODE": "off"}), ModeDev); err != nil || off.Mode != AuthModeOff {
		t.Fatalf("dev off mode: %+v %v", off, err)
	}
	for name, change := range map[string]map[string]string{
		"missing client": {"AUTH_OIDC_CLIENT_ID": ""},
		"relative url":   {"AUTH_PUBLIC_URL": "trends.example.org"},
		"bad email":      {"AUTH_BOOTSTRAP_ADMIN_EMAIL": "Admin <admin@example.org>"},
		"short ttl":      {"AUTH_SESSION_TTL": "10m"},
		"short token":    {"SERVER_SERVICE_TOKEN": "short"},
		"unknown mode":   {"AUTH_MODE": "basic"},
	} {
		values := requiredMongoValues()
		for key, value := range change {
			values[key] = value
		}
		if _, err := loadAuth(mapLookup(values), ModeProduction); err == nil {
			t.Errorf("%s: expected an error", name)
		}
	}
	values := requiredMongoValues()
	values["AUTH_BOOTSTRAP_ADMIN_EMAIL"] = "Admin@Example.org"
	values["SERVER_SERVICE_TOKEN"] = strings.Repeat("x", 40)
	cfg, err = loadAuth(mapLookup(values), ModeProduction)
	if err != nil || cfg.BootstrapAdminEmail != "admin@example.org" {
		t.Fatalf("email should be lower-cased: %+v %v", cfg, err)
	}
}
