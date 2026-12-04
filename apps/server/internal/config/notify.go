package config

import (
	"fmt"
	"strconv"
	"strings"
	"time"
)

const (
	defaultSMTPPort      = 587
	defaultNotifyTimeout = 10 * time.Second
)

// NotifyConfig holds environment-sourced credentials for Email (SMTP) and Telegram notifications (plan v0.9 3.16).
// Both channels are optional; leaving one unconfigured keeps the server starting cleanly and marks that channel unconfigured in the UI.
type NotifyConfig struct {
	SMTPHost         string
	SMTPPort         int
	SMTPUser         string
	SMTPPassword     string
	SMTPFrom         string
	TelegramBotToken string
	// PublicURL is the dashboard origin (AUTH_PUBLIC_URL) used to build clickable links in messages.
	PublicURL      string
	Mode           Mode
	RequestTimeout time.Duration
}

// EmailConfigured reports whether SMTP host and sender address are set.
func (c NotifyConfig) EmailConfigured() bool {
	return c.SMTPHost != "" && c.SMTPFrom != ""
}

// TelegramConfigured reports whether a Telegram bot token is set.
func (c NotifyConfig) TelegramConfigured() bool {
	return c.TelegramBotToken != ""
}

// DefaultNotifyConfig returns safe defaults with both channels unconfigured.
func DefaultNotifyConfig() NotifyConfig {
	return NotifyConfig{SMTPPort: defaultSMTPPort, RequestTimeout: defaultNotifyTimeout, Mode: ModeDev}
}

// loadNotify reads optional SMTP_* and TELEGRAM_BOT_TOKEN variables without logging or persisting secrets.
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
	return cfg, nil
}
