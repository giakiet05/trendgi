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
	for key, value := range map[string]string{"SCRAPER_NEWS_URL": "ftp://localhost", "SCRAPER_THREADS_URL": "http://u:p@host", "SCRAPER_TIKTOK_URL": "http://localhost/?secret=x", "SCRAPER_REQUEST_TIMEOUT": "0s", "SCRAPER_POLL_INTERVAL": "bad", "SCRAPER_UNAVAILABLE_TIMEOUT": "-1s", "SCRAPER_QUEUE_TIKTOK_BATCH_SIZE": "101", "SCRAPER_QUEUE_TIKTOK_BATCH_WAIT": "0s", "SCRAPER_QUEUE_TIKTOK_TARGET_DELAY": "-5s"} {
		if _, err := loadScrapers(mapLookup(map[string]string{key: value})); err == nil || !strings.Contains(err.Error(), key) {
			t.Fatalf("accepted %s: %v", key, err)
		}
	}
}

// TestTikTokQueueConfiguration reads the pace of TikTok batches; blank values keep the defaults.
func TestTikTokQueueConfiguration(t *testing.T) {
	cfg, err := loadScrapers(mapLookup(map[string]string{"SCRAPER_QUEUE_TIKTOK_BATCH_SIZE": "50", "SCRAPER_QUEUE_TIKTOK_BATCH_WAIT": "1h", "SCRAPER_QUEUE_TIKTOK_TARGET_DELAY": "35s"}))
	if err != nil || cfg.TikTokBatchSize != 50 || cfg.TikTokBatchWait != time.Hour || cfg.TikTokTargetDelay != 35*time.Second {
		t.Fatalf("overrides: %#v %v", cfg, err)
	}
	cfg, err = loadScrapers(mapLookup(map[string]string{"SCRAPER_QUEUE_TIKTOK_BATCH_SIZE": "", "SCRAPER_QUEUE_TIKTOK_BATCH_WAIT": "", "SCRAPER_QUEUE_TIKTOK_TARGET_DELAY": ""}))
	if err != nil || cfg != DefaultScraperConfig() {
		t.Fatalf("blank values: %#v %v", cfg, err)
	}
}
