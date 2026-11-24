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
	// IngestSchedule seeds the stored automatic INGEST schedule on its first read (v0.6 round 0).
	IngestSchedule IngestScheduleSeed
}

// IngestScheduleSeed is the validated PIPELINE_INGEST_* schedule; Enabled is false when the interval is empty.
type IngestScheduleSeed struct {
	Enabled         bool
	AnchorTime      string
	IntervalMinutes int
	Timezone        string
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
	seed, err := loadIngestSchedule(lookup)
	if err != nil {
		return cfg, err
	}
	cfg.IngestSchedule = seed
	return cfg, nil
}

// loadIngestSchedule reads PIPELINE_INGEST_INTERVAL (empty seeds a disabled schedule), PIPELINE_INGEST_ANCHOR and
// PIPELINE_INGEST_TIMEZONE; the anchor follows the scraper schedule rules (daily anchor, same-day slots).
func loadIngestSchedule(lookup lookupFunc) (IngestScheduleSeed, error) {
	seed := IngestScheduleSeed{AnchorTime: valueOrDefault(lookup, "PIPELINE_INGEST_ANCHOR", "01:00"), IntervalMinutes: 360,
		Timezone: valueOrDefault(lookup, "PIPELINE_INGEST_TIMEZONE", "Asia/Ho_Chi_Minh")}
	if raw := valueOrDefault(lookup, "PIPELINE_INGEST_INTERVAL", ""); raw != "" {
		interval, err := time.ParseDuration(raw)
		if err != nil || interval < time.Minute || interval%time.Minute != 0 {
			return seed, fmt.Errorf("PIPELINE_INGEST_INTERVAL must be a whole number of minutes such as 6h")
		}
		seed.Enabled, seed.IntervalMinutes = true, int(interval/time.Minute)
	}
	if _, err := schedule.New(seed.Timezone, seed.AnchorTime, time.Duration(seed.IntervalMinutes)*time.Minute); err != nil {
		return seed, fmt.Errorf("PIPELINE_INGEST_*: %w", err)
	}
	return seed, nil
}
