package config

import (
	"fmt"
	"net/url"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/schedule"
)

// ProcessorConfig contains the private Processor worker endpoint and the automatic INGEST schedule.
type ProcessorConfig struct {
	URL            string
	RequestTimeout time.Duration
	// IngestSchedule starts INGEST runs automatically; nil when PIPELINE_INGEST_INTERVAL is empty.
	IngestSchedule *schedule.Plan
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
	plan, err := loadIngestSchedule(lookup)
	if err != nil {
		return cfg, err
	}
	cfg.IngestSchedule = plan
	return cfg, nil
}

// loadIngestSchedule reads PIPELINE_INGEST_INTERVAL (empty disables), PIPELINE_INGEST_ANCHOR and
// PIPELINE_INGEST_TIMEZONE; the anchor follows the scraper schedule rules (daily anchor, same-day slots).
func loadIngestSchedule(lookup lookupFunc) (*schedule.Plan, error) {
	raw := valueOrDefault(lookup, "PIPELINE_INGEST_INTERVAL", "")
	if raw == "" {
		return nil, nil
	}
	interval, err := time.ParseDuration(raw)
	if err != nil {
		return nil, fmt.Errorf("PIPELINE_INGEST_INTERVAL must be a duration such as 6h")
	}
	plan, err := schedule.New(valueOrDefault(lookup, "PIPELINE_INGEST_TIMEZONE", "Asia/Ho_Chi_Minh"),
		valueOrDefault(lookup, "PIPELINE_INGEST_ANCHOR", "01:00"), interval)
	if err != nil {
		return nil, fmt.Errorf("PIPELINE_INGEST_*: %w", err)
	}
	return &plan, nil
}
