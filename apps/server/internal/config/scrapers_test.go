package config

import (
	"strings"
	"testing"
	"time"
)

// TestScraperConfiguration checks defaults, overrides, and invalid control settings.
func TestScraperConfiguration(t *testing.T) {
	defaults, err := loadScrapers(mapLookup(nil))
	if err != nil || defaults != DefaultScraperConfig() {
		t.Fatalf("defaults: %#v %v", defaults, err)
	}
	cfg, err := loadScrapers(mapLookup(map[string]string{"SCRAPER_NEWS_URL": "http://localhost:9000", "SCRAPER_REQUEST_TIMEOUT": "7s", "SCRAPER_POLL_INTERVAL": "100ms", "SCRAPER_UNAVAILABLE_TIMEOUT": "1m"}))
	if err != nil || cfg.NewsURL != "http://localhost:9000" || cfg.RequestTimeout != 7*time.Second || cfg.PollInterval != 100*time.Millisecond || cfg.UnavailableTimeout != time.Minute {
		t.Fatalf("overrides: %#v %v", cfg, err)
	}
	for key, value := range map[string]string{"SCRAPER_NEWS_URL": "ftp://localhost", "SCRAPER_THREADS_URL": "http://u:p@host", "SCRAPER_TIKTOK_URL": "http://localhost/?secret=x", "SCRAPER_REQUEST_TIMEOUT": "0s", "SCRAPER_POLL_INTERVAL": "bad", "SCRAPER_UNAVAILABLE_TIMEOUT": "-1s"} {
		if _, err := loadScrapers(mapLookup(map[string]string{key: value})); err == nil || !strings.Contains(err.Error(), key) {
			t.Fatalf("accepted %s: %v", key, err)
		}
	}
}
