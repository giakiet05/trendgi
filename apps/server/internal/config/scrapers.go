package config

import (
	"fmt"
	"net/url"
	"time"
)

// ScraperConfig contains private scraper endpoints and reconciliation timings.
type ScraperConfig struct {
	ThreadsURL         string
	TikTokURL          string
	YouTubeURL         string
	NewsURL            string
	FacebookURL        string
	RequestTimeout     time.Duration
	PollInterval       time.Duration
	UnavailableTimeout time.Duration
	// QueueSources is a comma-separated list of sources that use the crawl queue instead of schedule slots
	// until an admin chooses a mode for them; empty means none. The scraper module validates the names.
	QueueSources string
}

// DefaultScraperConfig supplies Docker service URLs and bounded control timings.
func DefaultScraperConfig() ScraperConfig {
	return ScraperConfig{ThreadsURL: "http://threads-scraper:8000", TikTokURL: "http://tiktok-scraper:8000", YouTubeURL: "http://youtube-scraper:8000", NewsURL: "http://news-scraper:8000", FacebookURL: "http://facebook-scraper:8000", RequestTimeout: 5 * time.Second, PollInterval: 2 * time.Second, UnavailableTimeout: 2 * time.Minute}
}

// loadScrapers reads optional control settings and rejects invalid endpoints.
func loadScrapers(lookup lookupFunc) (ScraperConfig, error) {
	cfg := DefaultScraperConfig()
	for _, entry := range []struct {
		key   string
		value *string
	}{
		{"SCRAPER_THREADS_URL", &cfg.ThreadsURL}, {"SCRAPER_TIKTOK_URL", &cfg.TikTokURL}, {"SCRAPER_YOUTUBE_URL", &cfg.YouTubeURL}, {"SCRAPER_NEWS_URL", &cfg.NewsURL}, {"SCRAPER_FACEBOOK_URL", &cfg.FacebookURL},
	} {
		*entry.value = valueOrDefault(lookup, entry.key, *entry.value)
		u, err := url.Parse(*entry.value)
		if err != nil || u == nil || (u.Scheme != "http" && u.Scheme != "https") || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" {
			return cfg, fmt.Errorf("%s must be an HTTP service URL without credentials, query, or fragment", entry.key)
		}
	}
	cfg.QueueSources = valueOrDefault(lookup, "SCRAPER_QUEUE_SOURCES", "")
	for _, entry := range []struct {
		key   string
		value *time.Duration
	}{
		{"SCRAPER_REQUEST_TIMEOUT", &cfg.RequestTimeout}, {"SCRAPER_POLL_INTERVAL", &cfg.PollInterval}, {"SCRAPER_UNAVAILABLE_TIMEOUT", &cfg.UnavailableTimeout},
	} {
		duration, err := parsePositiveDuration(lookup, entry.key, *entry.value)
		if err != nil {
			return cfg, err
		}
		*entry.value = duration
	}
	return cfg, nil
}
