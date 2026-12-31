package config

import (
	"fmt"
	"strconv"
	"strings"
	"time"
)

const (
	defaultSMTPPort               = 587
	defaultNotifyTimeout          = 10 * time.Second
	defaultMemoryThresholdPercent = 85
	defaultMemoryAlertInterval    = 2 * time.Minute
	defaultMemoryAlertCooldown    = 30 * time.Minute
	defaultProcessorMemoryLimitMB = int64(3072)
)

// NotifyConfig holds environment-sourced credentials for Email (SMTP) and Telegram notifications (plan v0.9 3.16),
// plus optional Prometheus polling settings for container RAM alerts (plan v0.9.35).
type NotifyConfig struct {
	SMTPHost         string
	SMTPPort         int
	SMTPUser         string
	SMTPPassword     string
	SMTPFrom         string
	TelegramBotToken string
	// PublicURL is the dashboard origin (AUTH_PUBLIC_URL) used to build clickable links in messages.
	PublicURL                   string
	Mode                        Mode
	RequestTimeout              time.Duration
	PrometheusURL               string
	MemoryAlertThresholdPercent int
	MemoryAlertInterval         time.Duration
	MemoryAlertCooldown         time.Duration
	ProcessorMemoryLimitMB      int64
}

// EmailConfigured reports whether SMTP host and sender address are set.
func (c NotifyConfig) EmailConfigured() bool {
	return c.SMTPHost != "" && c.SMTPFrom != ""
}

// TelegramConfigured reports whether a Telegram bot token is set.
func (c NotifyConfig) TelegramConfigured() bool {
	return c.TelegramBotToken != ""
}

// MemoryAlertsConfigured reports whether Prometheus polling is configured for container RAM alerts.
func (c NotifyConfig) MemoryAlertsConfigured() bool {
	return c.PrometheusURL != ""
}

// DefaultNotifyConfig returns safe defaults with both channels and memory polling unconfigured.
func DefaultNotifyConfig() NotifyConfig {
	return NotifyConfig{
		SMTPPort:                    defaultSMTPPort,
		RequestTimeout:              defaultNotifyTimeout,
		Mode:                        ModeDev,
		MemoryAlertThresholdPercent: defaultMemoryThresholdPercent,
		MemoryAlertInterval:         defaultMemoryAlertInterval,
		MemoryAlertCooldown:         defaultMemoryAlertCooldown,
		ProcessorMemoryLimitMB:      defaultProcessorMemoryLimitMB,
	}
}

// loadNotify reads optional SMTP_*, TELEGRAM_BOT_TOKEN and Prometheus RAM alert variables without logging secrets.
func loadNotify(lookup lookupFunc, auth AuthConfig, mode Mode) (NotifyConfig, error) {
	cfg := DefaultNotifyConfig()
	cfg.PublicURL = strings.TrimRight(auth.PublicURL, "/")
	cfg.Mode = mode
	cfg.SMTPHost = strings.TrimSpace(valueOrDefault(lookup, "SMTP_HOST", ""))
	if rawPort := strings.TrimSpace(valueOrDefault(lookup, "SMTP_PORT", "")); rawPort != "" {
		port, err := strconv.Atoi(rawPort)
		if err != nil || port < 1 || port > 65535 {
			return cfg, fmt.Errorf("SMTP_PORT must be a valid TCP port (1-65535)")
		}
		cfg.SMTPPort = port
	}
	cfg.SMTPUser = strings.TrimSpace(valueOrDefault(lookup, "SMTP_USER", ""))
	cfg.SMTPPassword = valueOrDefault(lookup, "SMTP_PASSWORD", "")
	cfg.SMTPFrom = strings.TrimSpace(valueOrDefault(lookup, "SMTP_FROM", cfg.SMTPUser))
	cfg.TelegramBotToken = strings.TrimSpace(valueOrDefault(lookup, "TELEGRAM_BOT_TOKEN", ""))
	timeout, err := parsePositiveDuration(lookup, "NOTIFY_REQUEST_TIMEOUT", cfg.RequestTimeout)
	if err != nil {
		return cfg, err
	}
	cfg.RequestTimeout = timeout
	cfg.PrometheusURL = strings.TrimRight(strings.TrimSpace(valueOrDefault(lookup, "PROMETHEUS_URL", "")), "/")
	if raw := strings.TrimSpace(valueOrDefault(lookup, "MEMORY_ALERT_THRESHOLD_PERCENT", "")); raw != "" {
		pct, err := strconv.Atoi(raw)
		if err != nil || pct < 1 || pct > 100 {
			return cfg, fmt.Errorf("MEMORY_ALERT_THRESHOLD_PERCENT must be between 1 and 100")
		}
		cfg.MemoryAlertThresholdPercent = pct
	}
	memInterval, err := parsePositiveDuration(lookup, "MEMORY_ALERT_INTERVAL", cfg.MemoryAlertInterval)
	if err != nil {
		return cfg, err
	}
	cfg.MemoryAlertInterval = memInterval
	memCooldown, err := parsePositiveDuration(lookup, "MEMORY_ALERT_COOLDOWN", cfg.MemoryAlertCooldown)
	if err != nil {
		return cfg, err
	}
	cfg.MemoryAlertCooldown = memCooldown
	if raw := strings.TrimSpace(valueOrDefault(lookup, "PROCESSOR_MEMORY_LIMIT_MB", "")); raw != "" {
		mb, err := strconv.ParseInt(raw, 10, 64)
		if err != nil || mb < 1 {
			return cfg, fmt.Errorf("PROCESSOR_MEMORY_LIMIT_MB must be a positive integer")
		}
		cfg.ProcessorMemoryLimitMB = mb
	}
	return cfg, nil
}
