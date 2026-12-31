// Package notify delivers operational notifications over Email (SMTP) and Telegram (plan v0.9 section 3.16).
//
// Credentials stay in environment variables (SMTP_*, TELEGRAM_BOT_TOKEN); MongoDB stores only non-secret
// channel toggles, recipients, event subscriptions, digest scheduling and delivery state.
package notify

import (
	"context"
	"errors"
	"fmt"
	"net/mail"
	"regexp"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/schedule"
)

const (
	// SettingsCollection stores the single notification settings document (`_id: "current"`).
	SettingsCollection = "notification_settings"
	// DefaultDigestAnchor is the default local HH:MM of the first daily digest.
	DefaultDigestAnchor = "08:00"
	// DefaultDigestTimezone is the default IANA timezone for the digest schedule.
	DefaultDigestTimezone = "Asia/Ho_Chi_Minh"
	// DefaultDigestIntervalMinutes runs the digest once a day by default.
	DefaultDigestIntervalMinutes = 1440
	// MinDigestIntervalMinutes prevents overly frequent digest spam.
	MinDigestIntervalMinutes = 60
	// MaxDigestIntervalMinutes caps the interval to once a day, matching internal/schedule.
	MaxDigestIntervalMinutes = 1440
	// MaxRecipients caps email recipients and Telegram chat IDs per settings document.
	MaxRecipients = 20
)

// Channel identifies a notification delivery channel.
type Channel string

const (
	// ChannelEmail delivers plain-text emails via SMTP.
	ChannelEmail Channel = "email"
	// ChannelTelegram delivers messages via the Telegram Bot API.
	ChannelTelegram Channel = "telegram"
)

// Domain errors mapped by the HTTP handler.
var (
	ErrRevisionConflict    = errors.New("notification settings changed concurrently")
	ErrDatabaseUnavailable = errors.New("notification database unavailable")
	ErrChannelDisabled     = errors.New("notification channel is not configured or has no recipients")
)

// ValidationError reports a single invalid settings field.
type ValidationError struct {
	Field   string
	Message string
}

// Error returns a readable "field: message" description.
func (e ValidationError) Error() string { return e.Field + ": " + e.Message }

// Message is the channel-agnostic notification payload sent by a Notifier.
type Message struct {
	Subject string
	Body    string
}

// Notifier sends one message to one or more recipients on a specific channel.
type Notifier interface {
	Channel() Channel
	Configured() bool
	Send(ctx context.Context, recipients []string, msg Message) error
}

// DigestSchedule controls periodic system status digests using the shared daily-anchored schedule rules.
type DigestSchedule struct {
	Enabled         bool   `json:"enabled" bson:"enabled"`
	AnchorTime      string `json:"anchor_time" bson:"anchor_time"`
	IntervalMinutes int    `json:"interval_minutes" bson:"interval_minutes"`
	Timezone        string `json:"timezone" bson:"timezone"`
}

// Plan converts the digest schedule into a validated internal/schedule.Plan.
func (d DigestSchedule) Plan() (schedule.Plan, error) {
	return schedule.New(d.Timezone, d.AnchorTime, time.Duration(d.IntervalMinutes)*time.Minute)
}

// Settings is the single stored notification configuration document (`notification_settings._id = "current"`).
// It contains no secrets; SMTP and Telegram credentials are always loaded from environment variables.
type Settings struct {
	EmailEnabled       bool              `json:"email_enabled" bson:"email_enabled"`
	EmailRecipients    []string          `json:"email_recipients" bson:"email_recipients"`
	TelegramEnabled    bool              `json:"telegram_enabled" bson:"telegram_enabled"`
	TelegramChatIDs    []string          `json:"telegram_chat_ids" bson:"telegram_chat_ids"`
	OnAutoApprove      bool              `json:"on_auto_approve" bson:"on_auto_approve"`
	OnAlerts           bool              `json:"on_alerts" bson:"on_alerts"`
	OnNewTrend         bool              `json:"on_new_trend" bson:"on_new_trend"`
	OnRunSummary       bool              `json:"on_run_summary" bson:"on_run_summary"`
	OnHighMemory       bool              `json:"on_high_memory" bson:"on_high_memory"`
	Digest             DigestSchedule    `json:"digest" bson:"digest"`
	LastDigestSlot     *time.Time        `json:"last_digest_slot,omitempty" bson:"last_digest_slot,omitempty"`
	LastNotifiedTrends map[string]string `json:"-" bson:"last_notified_trends,omitempty"`
	LastSentAt         *time.Time        `json:"last_sent_at" bson:"last_sent_at,omitempty"`
	LastError          *string           `json:"last_error" bson:"last_error,omitempty"`
	LastErrorAt        *time.Time        `json:"last_error_at" bson:"last_error_at,omitempty"`
	Revision           int64             `json:"revision" bson:"revision"`
	UpdatedAt          time.Time         `json:"updated_at" bson:"updated_at"`
}

// DigestScheduleView augments DigestSchedule with the computed next run timestamp for the dashboard.
type DigestScheduleView struct {
	Enabled         bool       `json:"enabled"`
	AnchorTime      string     `json:"anchor_time"`
	IntervalMinutes int        `json:"interval_minutes"`
	Timezone        string     `json:"timezone"`
	NextRunAt       *time.Time `json:"next_run_at"`
}

// SettingsView is the public response of GET/PUT `/api/v1/admin/notifications/settings`.
// It exposes whether each channel has credentials configured in the environment without revealing values.
type SettingsView struct {
	EmailConfigured             bool               `json:"email_configured"`
	TelegramConfigured          bool               `json:"telegram_configured"`
	MemoryAlertsConfigured      bool               `json:"memory_alerts_configured"`
	MemoryAlertThresholdPercent int                `json:"memory_alert_threshold_percent"`
	EmailEnabled                bool               `json:"email_enabled"`
	EmailRecipients             []string           `json:"email_recipients"`
	TelegramEnabled             bool               `json:"telegram_enabled"`
	TelegramChatIDs             []string           `json:"telegram_chat_ids"`
	OnAutoApprove               bool               `json:"on_auto_approve"`
	OnAlerts                    bool               `json:"on_alerts"`
	OnNewTrend                  bool               `json:"on_new_trend"`
	OnRunSummary                bool               `json:"on_run_summary"`
	OnHighMemory                bool               `json:"on_high_memory"`
	Digest             DigestScheduleView `json:"digest"`
	LastDigestSlot     *time.Time         `json:"last_digest_slot"`
	LastSentAt         *time.Time         `json:"last_sent_at"`
	LastError          *string            `json:"last_error"`
	LastErrorAt        *time.Time         `json:"last_error_at"`
	Revision           int64              `json:"revision"`
	UpdatedAt          time.Time          `json:"updated_at"`
}

// SettingsUpdate carries editable fields from PUT `/api/v1/admin/notifications/settings`.
type SettingsUpdate struct {
	EmailEnabled    bool           `json:"email_enabled"`
	EmailRecipients []string       `json:"email_recipients"`
	TelegramEnabled bool           `json:"telegram_enabled"`
	TelegramChatIDs []string       `json:"telegram_chat_ids"`
	OnAutoApprove   bool           `json:"on_auto_approve"`
	OnAlerts        bool           `json:"on_alerts"`
	OnNewTrend      bool           `json:"on_new_trend"`
	OnRunSummary    bool           `json:"on_run_summary"`
	OnHighMemory    bool           `json:"on_high_memory"`
	Digest          DigestSchedule `json:"digest"`
}

// ChannelResult reports the outcome of sending a notification on one channel.
type ChannelResult struct {
	Channel    Channel `json:"channel"`
	Status     string  `json:"status"` // "sent", "skipped", "failed"
	Recipients int     `json:"recipients"`
	Error      *string `json:"error,omitempty"`
}

// SendReport summarizes a test or event delivery across channels.
type SendReport struct {
	SentAt  time.Time       `json:"sent_at"`
	Results []ChannelResult `json:"results"`
}

// AutoApproveItem describes one keyword proposal approved automatically by the LLM (section 3.14).
type AutoApproveItem struct {
	ProposalID string
	Query      string
	TopicID    string
	TopicName  string
	Sources    []string
	Score      int
	Reason     string
	TTLHours   int
}

// AutoApproveSummary groups all proposals auto-approved during one processing run.
type AutoApproveSummary struct {
	RunID         string
	Approved      []AutoApproveItem
	PendingRemain int64
	OccurredAt    time.Time
}

// DigestTopicTrend summarizes a live open trend for the status digest.
type DigestTopicTrend struct {
	ID       string
	Title    string
	Status   string
	Posts24h int64
}

// DigestScraperActivity summarizes one scraper source over the last 24 hours plus its latest run health.
type DigestScraperActivity struct {
	Source        string
	Posts24h      int64
	Runs24h       int64
	FailedRuns24h int64
	LatestStatus  string
	LatestHealth  string
	Message       string
}

// DigestSummary aggregates operational metrics for the scheduled digest message.
type DigestSummary struct {
	GeneratedAt          time.Time
	PostsLast24h         int64
	PostsPrev24h         int64
	Scrapers             []DigestScraperActivity
	LatestRunID          string
	LatestRunStatus      string
	LatestRunAt          *time.Time
	ActiveTopics         int64
	OpenTrends           int64
	EmergingTrends       int64
	RisingTrends         int64
	FallingTrends        int64
	TopTrends            []DigestTopicTrend
	ActiveKeywords       int64
	ActivatedKeywords24h int64
	ArchivedKeywords24h  int64
	PendingProposals     int64
	LatestBackupStatus   string
	LatestBackupAt       *time.Time
}

// FailureAlert describes an operational failure from a pipeline, scraper or backup run.
type FailureAlert struct {
	Kind       string // "pipeline", "scraper", "backup"
	RunID      string
	Source     string // scraper source when Kind == "scraper"
	Status     string
	FailedStep string
	ErrorCode  string
	Message    string
	OccurredAt time.Time
}

// TrendAlert describes one live trend that newly opened or ended. Its title and summary belong to the topic.
type TrendAlert struct {
	ID        string
	TopicID   string
	Title     string
	Status    string
	Summary   string
	Posts24h  int64
	PeakPosts int64
}

// PipelineRunReportSummary packages a finished pipeline run and its computed RunReport for notifications.
type PipelineRunReportSummary struct {
	RunID                       string
	Kind                        string
	Trigger                     string
	Status                      string
	StartedAt                   *time.Time
	FinishedAt                  *time.Time
	Verdict                     string
	Warnings                    []string
	DurationMs                  int64
	PeakRSSMB                   *int64
	PeakRSSStep                 string
	MemoryLimitMB               int64
	MemoryThresholdPercent      int
	RecordsSealed               int64
	TopicsCreated               int64
	TopicsAnalyzed              int64
	TopicsReused                int64
	TopicsIncomplete            int64
	TopicsFailed                int64
	PostPicksFailed             int64
	ReviewsFailed               int64
	FacetCallsFailed            int64
	FacetsCreated               int64
	FacetSummariesWritten       int64
	TrendsOpened                int64
	TrendsUpdated               int64
	LLMInputTokens              int64
	LLMOutputTokens             int64
	LLMCacheHits                int64
	LLMUnexpectedReasoningCalls int64
	TopicEffort                 string
	ErrorCode                   string
	ErrorMessage                string
}

// MemoryAlert represents one container whose memory working set exceeds the configured alert threshold.
type MemoryAlert struct {
	Namespace string
	Pod       string
	Container string
	UsedMB    int64
	LimitMB   int64
	Percent   float64
}

// DefaultSettings returns safe initial settings with both channels off and sensible event defaults.
func DefaultSettings() Settings {
	return Settings{
		EmailEnabled:       false,
		EmailRecipients:    []string{},
		TelegramEnabled:    false,
		TelegramChatIDs:    []string{},
		OnAutoApprove:      true,
		OnAlerts:           true,
		OnNewTrend:         false,
		OnRunSummary:       true,
		OnHighMemory:       true,
		Digest:             DigestSchedule{Enabled: true, AnchorTime: DefaultDigestAnchor, IntervalMinutes: DefaultDigestIntervalMinutes, Timezone: DefaultDigestTimezone},
		LastNotifiedTrends: map[string]string{},
	}
}

var telegramChatIDPattern = regexp.MustCompile(`^(-?\d+|@[A-Za-z0-9_]{5,64})$`)

// NormalizeAndValidate cleans recipients and validates all editable fields of a SettingsUpdate.
//
// Returns the normalized SettingsUpdate or a ValidationError naming the first invalid field.
func (u SettingsUpdate) NormalizeAndValidate() (SettingsUpdate, error) {
	emails, err := normalizeEmails(u.EmailRecipients)
	if err != nil {
		return SettingsUpdate{}, err
	}
	chats, err := normalizeTelegramChatIDs(u.TelegramChatIDs)
	if err != nil {
		return SettingsUpdate{}, err
	}
	digest := u.Digest
	digest.AnchorTime = strings.TrimSpace(digest.AnchorTime)
	digest.Timezone = strings.TrimSpace(digest.Timezone)
	if digest.Timezone == "" {
		digest.Timezone = DefaultDigestTimezone
	}
	if digest.IntervalMinutes < MinDigestIntervalMinutes || digest.IntervalMinutes > MaxDigestIntervalMinutes {
		return SettingsUpdate{}, ValidationError{
			Field:   "digest.interval_minutes",
			Message: fmt.Sprintf("must be between %d and %d", MinDigestIntervalMinutes, MaxDigestIntervalMinutes),
		}
	}
	if _, err := digest.Plan(); err != nil {
		return SettingsUpdate{}, ValidationError{Field: "digest", Message: err.Error()}
	}
	u.EmailRecipients = emails
	u.TelegramChatIDs = chats
	u.Digest = digest
	return u, nil
}

// normalizeEmails trims, deduplicates and validates SMTP recipient addresses.
func normalizeEmails(raw []string) ([]string, error) {
	seen := make(map[string]struct{}, len(raw))
	out := make([]string, 0, len(raw))
	for _, entry := range raw {
		trimmed := strings.TrimSpace(entry)
		if trimmed == "" {
			continue
		}
		if strings.ContainsAny(trimmed, "\r\n") {
			return nil, ValidationError{Field: "email_recipients", Message: "recipient address must not contain line breaks"}
		}
		parsed, err := mail.ParseAddress(trimmed)
		if err != nil || parsed.Address == "" || strings.ContainsAny(parsed.Address, "\r\n") {
			return nil, ValidationError{Field: "email_recipients", Message: fmt.Sprintf("invalid email address %q", trimmed)}
		}
		key := strings.ToLower(parsed.Address)
		if _, exists := seen[key]; exists {
			continue
		}
		seen[key] = struct{}{}
		out = append(out, parsed.Address)
	}
	if len(out) > MaxRecipients {
		return nil, ValidationError{Field: "email_recipients", Message: fmt.Sprintf("at most %d recipients are allowed", MaxRecipients)}
	}
	return out, nil
}

// normalizeTelegramChatIDs trims, deduplicates and validates numeric chat IDs or @channel handles.
func normalizeTelegramChatIDs(raw []string) ([]string, error) {
	seen := make(map[string]struct{}, len(raw))
	out := make([]string, 0, len(raw))
	for _, entry := range raw {
		trimmed := strings.TrimSpace(entry)
		if trimmed == "" {
			continue
		}
		if !telegramChatIDPattern.MatchString(trimmed) {
			return nil, ValidationError{Field: "telegram_chat_ids", Message: fmt.Sprintf("invalid Telegram chat ID %q (expected numeric ID or @username)", trimmed)}
		}
		if _, exists := seen[trimmed]; exists {
			continue
		}
		seen[trimmed] = struct{}{}
		out = append(out, trimmed)
	}
	if len(out) > MaxRecipients {
		return nil, ValidationError{Field: "telegram_chat_ids", Message: fmt.Sprintf("at most %d chat IDs are allowed", MaxRecipients)}
	}
	return out, nil
}

// ToView projects stored settings and runtime channel readiness into the API response contract.
func (s Settings) ToView(emailConfigured, telegramConfigured bool, now time.Time) SettingsView {
	emails := s.EmailRecipients
	if emails == nil {
		emails = []string{}
	}
	chats := s.TelegramChatIDs
	if chats == nil {
		chats = []string{}
	}
	var nextRun *time.Time
	if s.Digest.Enabled {
		if plan, err := s.Digest.Plan(); err == nil {
			next := plan.Next(now)
			nextRun = &next
		}
	}
	return SettingsView{
		EmailConfigured:    emailConfigured,
		TelegramConfigured: telegramConfigured,
		EmailEnabled:       s.EmailEnabled,
		EmailRecipients:    emails,
		TelegramEnabled:    s.TelegramEnabled,
		TelegramChatIDs:    chats,
		OnAutoApprove:      s.OnAutoApprove,
		OnAlerts:           s.OnAlerts,
		OnNewTrend:         s.OnNewTrend,
		OnRunSummary:       s.OnRunSummary,
		OnHighMemory:       s.OnHighMemory,
		Digest: DigestScheduleView{
			Enabled:         s.Digest.Enabled,
			AnchorTime:      s.Digest.AnchorTime,
			IntervalMinutes: s.Digest.IntervalMinutes,
			Timezone:        s.Digest.Timezone,
			NextRunAt:       nextRun,
		},
		LastDigestSlot: s.LastDigestSlot,
		LastSentAt:     s.LastSentAt,
		LastError:      s.LastError,
		LastErrorAt:    s.LastErrorAt,
		Revision:       s.Revision,
		UpdatedAt:      s.UpdatedAt,
	}
}
