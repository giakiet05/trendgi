package config

import (
	"fmt"
	"net/url"
	"time"
)

// ProcessorConfig contains the private Processor worker endpoint.
type ProcessorConfig struct {
	URL            string
	RequestTimeout time.Duration
}

// DefaultProcessorConfig supplies the Docker service URL and a bounded request timeout.
func DefaultProcessorConfig() ProcessorConfig {
	return ProcessorConfig{URL: "http://processor:8000", RequestTimeout: 5 * time.Second}
}

// loadProcessor reads optional worker settings and rejects invalid endpoints.
func loadProcessor(lookup lookupFunc) (ProcessorConfig, error) {
	cfg := DefaultProcessorConfig()
	cfg.URL = valueOrDefault(lookup, "PROCESSOR_URL", cfg.URL)
	u, err := url.Parse(cfg.URL)
	if err != nil || u == nil || (u.Scheme != "http" && u.Scheme != "https") || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" {
		return cfg, fmt.Errorf("PROCESSOR_URL must be an HTTP service URL without credentials, query, or fragment")
	}
	timeout, err := parsePositiveDuration(lookup, "PROCESSOR_REQUEST_TIMEOUT", cfg.RequestTimeout)
	if err != nil {
		return cfg, err
	}
	cfg.RequestTimeout = timeout
	return cfg, nil
}
