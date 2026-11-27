package config

import (
	"fmt"
	"net/url"
	"time"
)

// ArchiverConfig is the private endpoint of the archiver service (plan v0.8 section 3.14).
type ArchiverConfig struct {
	URL            string
	RequestTimeout time.Duration
}

// DefaultArchiverConfig supplies the Docker service URL and a bounded request timeout.
func DefaultArchiverConfig() ArchiverConfig {
	return ArchiverConfig{URL: "http://archiver:8080", RequestTimeout: 10 * time.Second}
}

// loadArchiver reads ARCHIVER_URL (default http://archiver:8080) and ARCHIVER_REQUEST_TIMEOUT (default 10s).
func loadArchiver(lookup lookupFunc) (ArchiverConfig, error) {
	cfg := DefaultArchiverConfig()
	cfg.URL = valueOrDefault(lookup, "ARCHIVER_URL", cfg.URL)
	u, err := url.Parse(cfg.URL)
	if err != nil || u == nil || (u.Scheme != "http" && u.Scheme != "https") || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" {
		return cfg, fmt.Errorf("ARCHIVER_URL must be an HTTP service URL without credentials, query, or fragment")
	}
	timeout, err := parsePositiveDuration(lookup, "ARCHIVER_REQUEST_TIMEOUT", cfg.RequestTimeout)
	if err != nil {
		return cfg, err
	}
	cfg.RequestTimeout = timeout
	return cfg, nil
}
