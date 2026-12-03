package config

import (
	"testing"
	"time"
)

func TestLoadNotifyDefaultsAndValidation(t *testing.T) {
	lookup := func(values map[string]string) lookupFunc {
		return func(key string) (string, bool) {
			v, ok := values[key]
			return v, ok
		}
	}

	cfg, err := loadNotify(lookup(map[string]string{}), AuthConfig{PublicURL: "https://trend.example.com/"}, ModeProduction)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if cfg.EmailConfigured() || cfg.TelegramConfigured() {
		t.Fatalf("expected channels unconfigured by default")
	}
	if cfg.SMTPPort != 587 || cfg.RequestTimeout != 10*time.Second || cfg.PublicURL != "https://trend.example.com" {
		t.Fatalf("unexpected defaults: %+v", cfg)
	}

	cfg, err = loadNotify(lookup(map[string]string{
		"SMTP_HOST":              "smtp.gmail.com",
		"SMTP_PORT":              "465",
		"SMTP_USER":              "bot@example.com",
		"SMTP_PASSWORD":          "app-pass",
		"TELEGRAM_BOT_TOKEN":     "12345:secret",
		"NOTIFY_REQUEST_TIMEOUT": "15s",
	}), AuthConfig{}, ModeDev)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if !cfg.EmailConfigured() || !cfg.TelegramConfigured() {
		t.Fatalf("expected both channels configured: %+v", cfg)
	}
	if cfg.SMTPFrom != "bot@example.com" || cfg.SMTPPort != 465 || cfg.RequestTimeout != 15*time.Second {
		t.Fatalf("unexpected configured values: %+v", cfg)
	}

	if _, err := loadNotify(lookup(map[string]string{"SMTP_PORT": "99999"}), AuthConfig{}, ModeDev); err == nil {
		t.Fatalf("expected invalid SMTP_PORT to fail")
	}
	if _, err := loadNotify(lookup(map[string]string{"NOTIFY_REQUEST_TIMEOUT": "-1s"}), AuthConfig{}, ModeDev); err == nil {
		t.Fatalf("expected negative NOTIFY_REQUEST_TIMEOUT to fail")
	}
}
