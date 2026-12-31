package notify

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"strings"
	"sync"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/events"
)

const (
	defaultAlertCooldown   = 60 * time.Minute
	firstDigestGraceWindow = 15 * time.Minute
	defaultSendTimeout     = 25 * time.Second
)

// Options lets tests inject deterministic clocks, cooldowns and URLs.
type Options struct {
	Now                         func() time.Time
	AlertCooldown               time.Duration
	PublicURL                   string
	EnvMode                     string
	SendTimeout                 time.Duration
	PrometheusURL               string
	MemoryAlertThresholdPercent int
	MemoryAlertInterval         time.Duration
	MemoryAlertCooldown         time.Duration
	HTTPClient                  *http.Client
}

// Service coordinates notification settings, event-driven alerts, scheduled digests and test sends.
type Service struct {
	store    SettingsStore
	reader   SummaryReader
	email    Notifier
	telegram Notifier
	events   events.Publisher
	logger   *slog.Logger
	opts     Options

	cooldownMu sync.Mutex
	cooldowns  map[string]time.Time
}

// NewService constructs a notification service with validated dependencies.
func NewService(
	store SettingsStore,
	reader SummaryReader,
	email Notifier,
	telegram Notifier,
	publisher events.Publisher,
	logger *slog.Logger,
	opts Options,
) (*Service, error) {
	if store == nil || logger == nil {
		return nil, errors.New("notification settings store and logger are required")
	}
	if publisher == nil {
		publisher = events.Nop{}
	}
	if opts.Now == nil {
		opts.Now = func() time.Time { return time.Now().UTC() }
	}
	if opts.AlertCooldown <= 0 {
		opts.AlertCooldown = defaultAlertCooldown
	}
	if opts.SendTimeout <= 0 {
		opts.SendTimeout = defaultSendTimeout
	}
	if opts.EnvMode == "" {
		opts.EnvMode = "dev"
	}
	return &Service{
		store:     store,
		reader:    reader,
		email:     email,
		telegram:  telegram,
		events:    publisher,
		logger:    logger,
		opts:      opts,
		cooldowns: make(map[string]time.Time),
	}, nil
}

// GetSettings returns the current notification settings and environment channel readiness.
func (s *Service) GetSettings(ctx context.Context) (SettingsView, error) {
	settings, err := s.store.GetSettings(ctx)
	if err != nil {
		return SettingsView{}, err
	}
	return s.settingsView(settings, s.opts.Now()), nil
}

// UpdateSettings validates and persists editable settings using expectedRevision CAS.
func (s *Service) UpdateSettings(ctx context.Context, expectedRevision int64, update SettingsUpdate) (SettingsView, error) {
	clean, err := update.NormalizeAndValidate()
	if err != nil {
		return SettingsView{}, err
	}
	now := s.opts.Now()
	saved, err := s.store.UpdateSettings(ctx, expectedRevision, clean, now)
	if err != nil {
		return SettingsView{}, err
	}
	s.events.Publish(events.Event{Type: events.TypeNotifySettings})
	return s.settingsView(saved, now), nil
}

func (s *Service) settingsView(settings Settings, now time.Time) SettingsView {
	view := settings.ToView(s.emailConfigured(), s.telegramConfigured(), now)
	view.MemoryAlertsConfigured = s.opts.PrometheusURL != ""
	threshold := s.opts.MemoryAlertThresholdPercent
	if threshold <= 0 || threshold > 100 {
		threshold = 85
	}
	view.MemoryAlertThresholdPercent = threshold
	return view
}

// NotifyPipelineRun sends the run summary report immediately on all enabled channels.
func (s *Service) NotifyPipelineRun(ctx context.Context, runID string) (SendReport, error) {
	if s.reader == nil {
		return SendReport{}, ErrDatabaseUnavailable
	}
	settings, err := s.store.GetSettings(ctx)
	if err != nil {
		return SendReport{}, err
	}
	summary, err := s.reader.GetPipelineRunSummary(ctx, runID)
	if err != nil {
		return SendReport{}, err
	}
	if summary == nil {
		return SendReport{}, ErrDatabaseUnavailable
	}
	msg := FormatRunSummaryMessage(*summary, s.opts.PublicURL)
	return s.dispatch(ctx, settings, msg, true), nil
}

// SendTest sends a verification message through all currently enabled channels and reports per-channel outcomes.
func (s *Service) SendTest(ctx context.Context) (SendReport, error) {
	settings, err := s.store.GetSettings(ctx)
	if err != nil {
		return SendReport{}, err
	}
	now := s.opts.Now()
	msg := FormatTestMessage(s.opts.EnvMode, s.opts.PublicURL, now)
	report := s.dispatch(ctx, settings, msg, true)
	return report, nil
}

// SendDigestNow builds the live status digest immediately and delivers it on all enabled channels without moving the scheduled slot watermark.
func (s *Service) SendDigestNow(ctx context.Context) (SendReport, error) {
	if s.reader == nil {
		return SendReport{}, ErrDatabaseUnavailable
	}
	settings, err := s.store.GetSettings(ctx)
	if err != nil {
		return SendReport{}, err
	}
	now := s.opts.Now()
	summary, err := s.reader.BuildDigest(ctx, now)
	if err != nil {
		return SendReport{}, err
	}
	msg := FormatDigestMessage(summary, settings.Digest.Timezone, s.opts.PublicURL)
	return s.dispatch(ctx, settings, msg, true), nil
}

// NotifyAutoApprove sends one grouped notification for keywords auto-approved by the LLM (section 3.14).
// Delivery errors are logged and recorded on settings rather than failing the caller.
func (s *Service) NotifyAutoApprove(ctx context.Context, summary AutoApproveSummary) SendReport {
	if len(summary.Approved) == 0 {
		return SendReport{SentAt: s.opts.Now(), Results: []ChannelResult{}}
	}
	settings, err := s.store.GetSettings(ctx)
	if err != nil {
		s.logger.WarnContext(ctx, "failed to load notification settings for auto-approve", "error", err)
		return SendReport{SentAt: s.opts.Now(), Results: []ChannelResult{}}
	}
	if !settings.OnAutoApprove {
		return SendReport{SentAt: s.opts.Now(), Results: []ChannelResult{}}
	}
	if summary.OccurredAt.IsZero() {
		summary.OccurredAt = s.opts.Now()
	}
	msg := FormatAutoApproveMessage(summary, s.opts.PublicURL)
	return s.dispatch(ctx, settings, msg, false)
}

// RunDigestLoop periodically checks whether a scheduled digest slot is due until ctx is cancelled.
func (s *Service) RunDigestLoop(ctx context.Context, interval time.Duration) {
	if interval <= 0 {
		interval = time.Minute
	}
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	s.checkDigestOnce(ctx)
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			s.checkDigestOnce(ctx)
		}
	}
}

// checkDigestOnce sends the status digest when a scheduled slot is due and has not been sent yet.
func (s *Service) checkDigestOnce(ctx context.Context) {
	if s.reader == nil {
		return
	}
	settings, err := s.store.GetSettings(ctx)
	if err != nil {
		s.logger.WarnContext(ctx, "digest check failed to load settings", "error", err)
		return
	}
	if !settings.Digest.Enabled || !s.hasActiveChannel(settings) {
		return
	}
	plan, err := settings.Digest.Plan()
	if err != nil {
		s.logger.WarnContext(ctx, "invalid digest schedule", "error", err)
		return
	}
	now := s.opts.Now()
	slot := plan.Latest(now)
	if settings.LastDigestSlot != nil && !slot.After(*settings.LastDigestSlot) {
		return
	}
	// On first activation, skip slots far in the past so saving settings does not fire a stale digest immediately.
	if settings.LastDigestSlot == nil && now.Sub(slot) > firstDigestGraceWindow {
		if err := s.store.RecordDigestSlot(ctx, slot); err != nil {
			s.logger.WarnContext(ctx, "failed to initialize digest slot watermark", "error", err)
		}
		return
	}
	summary, err := s.reader.BuildDigest(ctx, now)
	if err != nil {
		s.logger.WarnContext(ctx, "failed to build status digest", "error", err)
		return
	}
	msg := FormatDigestMessage(summary, settings.Digest.Timezone, s.opts.PublicURL)
	report := s.dispatch(ctx, settings, msg, false)
	if anySent(report) {
		if err := s.store.RecordDigestSlot(ctx, slot); err != nil {
			s.logger.WarnContext(ctx, "failed to record sent digest slot", "error", err)
		}
	}
}

// RunEventLoop consumes internal hub events to trigger failure alerts and optional new-trend alerts.
func (s *Service) RunEventLoop(ctx context.Context, hub *events.Hub) {
	if hub == nil || s.reader == nil {
		return
	}
	ch, stop := hub.Subscribe()
	defer stop()
	for {
		select {
		case <-ctx.Done():
			return
		case ev := <-ch:
			s.handleEvent(ctx, ev)
		}
	}
}

// handleEvent processes one hub event with a bounded timeout so slow network I/O cannot stall shutdown.
func (s *Service) handleEvent(parentCtx context.Context, ev events.Event) {
	ctx, cancel := context.WithTimeout(parentCtx, s.opts.SendTimeout)
	defer cancel()

	switch ev.Type {
	case events.TypePipelineRun:
		switch ev.Status {
		case "FAILED", "UNKNOWN":
			s.handlePipelineFailure(ctx, ev.ID)
		case "COMPLETED":
			s.handlePipelineCompleted(ctx, ev.ID)
		}
	case events.TypeScraperRun:
		if ev.Status == "FAILED" || ev.Status == "UNKNOWN" || ev.Status == "COMPLETED" {
			s.handleScraperEvent(ctx, ev.ID)
		}
	case events.TypeBackupRun:
		if ev.Status == "FAILED" {
			s.handleBackupFailure(ctx, ev.ID)
		}
	}
}

func (s *Service) handlePipelineFailure(ctx context.Context, runID string) {
	if runID == "" {
		return
	}
	settings, err := s.store.GetSettings(ctx)
	if err != nil || !settings.OnAlerts || !s.hasActiveChannel(settings) {
		return
	}
	alert, err := s.reader.GetPipelineFailure(ctx, runID)
	if err != nil {
		s.logger.WarnContext(ctx, "failed to inspect failed pipeline run", "run_id", runID, "error", err)
		return
	}
	if alert == nil {
		return
	}
	s.sendFailureAlert(ctx, settings, "pipeline", *alert)
}

func (s *Service) handleScraperEvent(ctx context.Context, runID string) {
	if runID == "" {
		return
	}
	settings, err := s.store.GetSettings(ctx)
	if err != nil || !settings.OnAlerts || !s.hasActiveChannel(settings) {
		return
	}
	alert, err := s.reader.GetScraperFailure(ctx, runID)
	if err != nil {
		s.logger.WarnContext(ctx, "failed to inspect scraper run", "run_id", runID, "error", err)
		return
	}
	if alert == nil {
		return
	}
	key := "scraper:" + alert.Source
	s.sendFailureAlert(ctx, settings, key, *alert)
}

func (s *Service) handleBackupFailure(ctx context.Context, runID string) {
	if runID == "" {
		return
	}
	settings, err := s.store.GetSettings(ctx)
	if err != nil || !settings.OnAlerts || !s.hasActiveChannel(settings) {
		return
	}
	alert, err := s.reader.GetBackupFailure(ctx, runID)
	if err != nil {
		s.logger.WarnContext(ctx, "failed to inspect failed backup run", "run_id", runID, "error", err)
		return
	}
	if alert == nil {
		return
	}
	s.sendFailureAlert(ctx, settings, "backup", *alert)
}

func (s *Service) sendFailureAlert(ctx context.Context, settings Settings, cooldownKey string, alert FailureAlert) {
	now := s.opts.Now()
	if !s.allowAlert(cooldownKey, now) {
		s.logger.InfoContext(ctx, "suppressed duplicate failure alert during cooldown", "key", cooldownKey, "run_id", alert.RunID)
		return
	}
	msg := FormatFailureAlertMessage(alert, s.opts.PublicURL)
	report := s.dispatch(ctx, settings, msg, false)
	if anySent(report) {
		s.recordAlertSent(cooldownKey, now)
	}
}

func (s *Service) handlePipelineCompleted(ctx context.Context, runID string) {
	if runID == "" {
		return
	}
	settings, err := s.store.GetSettings(ctx)
	if err != nil || !s.hasActiveChannel(settings) {
		return
	}
	live, err := s.reader.IsLivePipelineRun(ctx, runID)
	if err != nil || !live {
		return
	}
	if settings.OnRunSummary || settings.OnAlerts {
		summary, err := s.reader.GetPipelineRunSummary(ctx, runID)
		if err != nil {
			s.logger.WarnContext(ctx, "failed to load pipeline run summary", "run_id", runID, "error", err)
		} else if summary != nil {
			urgentWarning := summary.Verdict == "WARNING" && (summary.LLMUnexpectedReasoningCalls > 0 || summary.TopicsIncomplete > 0)
			if settings.OnRunSummary || (settings.OnAlerts && urgentWarning) {
				msg := FormatRunSummaryMessage(*summary, s.opts.PublicURL)
				s.dispatch(ctx, settings, msg, false)
			}
		}
	}
	if !settings.OnNewTrend {
		return
	}
	open, err := s.reader.ListOpenTrends(ctx)
	if err != nil {
		s.logger.WarnContext(ctx, "failed to load open trends", "run_id", runID, "error", err)
		return
	}
	prev := settings.LastNotifiedTrends
	nextMap := make(map[string]string, len(open))
	fresh := make([]TrendAlert, 0)
	for _, trend := range open {
		nextMap[trend.ID] = trend.Status
		if _, seen := prev[trend.ID]; !seen {
			fresh = append(fresh, trend)
		}
	}
	gone := make([]string, 0)
	for id := range prev {
		if _, still := nextMap[id]; !still {
			gone = append(gone, id)
		}
	}
	ended, err := s.reader.ListCooledTrends(ctx, gone)
	if err != nil {
		s.logger.WarnContext(ctx, "failed to load ended trends", "run_id", runID, "error", err)
		return
	}
	if len(fresh) == 0 && len(ended) == 0 {
		// Trends closed by an admin leave the dedup map without a message.
		if len(gone) > 0 {
			if err := s.store.RecordNotifiedTrends(ctx, nextMap); err != nil {
				s.logger.WarnContext(ctx, "failed to prune notified trends", "error", err)
			}
		}
		return
	}
	msg := FormatTrendMessage(fresh, ended, s.opts.PublicURL, s.opts.Now())
	report := s.dispatch(ctx, settings, msg, false)
	if anySent(report) {
		if err := s.store.RecordNotifiedTrends(ctx, nextMap); err != nil {
			s.logger.WarnContext(ctx, "failed to persist notified trends", "error", err)
		}
	}
}

// dispatch sends msg to all enabled channels and records delivery telemetry on settings.
func (s *Service) dispatch(ctx context.Context, settings Settings, msg Message, recordSkipped bool) SendReport {
	now := s.opts.Now()
	report := SendReport{SentAt: now, Results: make([]ChannelResult, 0, 2)}

	sendOne := func(notifier Notifier, channel Channel, enabled bool, recipients []string) {
		if !enabled {
			if recordSkipped {
				reason := "channel disabled"
				report.Results = append(report.Results, ChannelResult{Channel: channel, Status: "skipped", Error: &reason})
			}
			return
		}
		if notifier == nil || !notifier.Configured() {
			reason := "environment credentials not configured"
			report.Results = append(report.Results, ChannelResult{Channel: channel, Status: "skipped", Error: &reason})
			return
		}
		if len(recipients) == 0 {
			reason := "no recipients configured"
			report.Results = append(report.Results, ChannelResult{Channel: channel, Status: "skipped", Error: &reason})
			return
		}
		sendCtx, cancel := context.WithTimeout(ctx, s.opts.SendTimeout)
		defer cancel()
		err := notifier.Send(sendCtx, recipients, msg)
		if err != nil {
			errMsg := err.Error()
			s.logger.WarnContext(ctx, "notification delivery failed", "channel", channel, "error", errMsg)
			report.Results = append(report.Results, ChannelResult{
				Channel:    channel,
				Status:     "failed",
				Recipients: len(recipients),
				Error:      &errMsg,
			})
			return
		}
		s.logger.InfoContext(ctx, "notification delivered", "channel", channel, "recipients", len(recipients), "subject", msg.Subject)
		report.Results = append(report.Results, ChannelResult{
			Channel:    channel,
			Status:     "sent",
			Recipients: len(recipients),
		})
	}

	sendOne(s.email, ChannelEmail, settings.EmailEnabled, settings.EmailRecipients)
	sendOne(s.telegram, ChannelTelegram, settings.TelegramEnabled, settings.TelegramChatIDs)

	s.persistDeliveryOutcome(ctx, report)
	return report
}

// persistDeliveryOutcome writes last_sent_at and last_error without failing the caller.
func (s *Service) persistDeliveryOutcome(ctx context.Context, report SendReport) {
	var sentAt *time.Time
	var errParts []string
	for _, res := range report.Results {
		if res.Status == "sent" {
			t := report.SentAt
			sentAt = &t
		} else if res.Status == "failed" && res.Error != nil {
			errParts = append(errParts, fmt.Sprintf("%s: %s", res.Channel, *res.Error))
		}
	}
	if sentAt == nil && len(errParts) == 0 {
		return
	}
	var errText *string
	var errAt *time.Time
	if len(errParts) > 0 {
		joined := strings.Join(errParts, "; ")
		errText = &joined
		t := report.SentAt
		errAt = &t
	}
	if err := s.store.RecordDelivery(ctx, sentAt, errText, errAt); err != nil {
		s.logger.WarnContext(ctx, "failed to record notification delivery state", "error", err)
		return
	}
	s.events.Publish(events.Event{Type: events.TypeNotifySettings})
}

func (s *Service) allowAlert(key string, now time.Time) bool {
	return s.allowAlertWithCooldown(key, now, s.opts.AlertCooldown)
}

func (s *Service) allowAlertWithCooldown(key string, now time.Time, cooldown time.Duration) bool {
	s.cooldownMu.Lock()
	defer s.cooldownMu.Unlock()
	last, ok := s.cooldowns[key]
	if !ok {
		return true
	}
	return now.Sub(last) >= cooldown
}

func (s *Service) recordAlertSent(key string, now time.Time) {
	s.cooldownMu.Lock()
	defer s.cooldownMu.Unlock()
	s.cooldowns[key] = now
}

func (s *Service) emailConfigured() bool {
	return s.email != nil && s.email.Configured()
}

func (s *Service) telegramConfigured() bool {
	return s.telegram != nil && s.telegram.Configured()
}

func (s *Service) hasActiveChannel(settings Settings) bool {
	emailReady := settings.EmailEnabled && s.emailConfigured() && len(settings.EmailRecipients) > 0
	telegramReady := settings.TelegramEnabled && s.telegramConfigured() && len(settings.TelegramChatIDs) > 0
	return emailReady || telegramReady
}

func anySent(report SendReport) bool {
	for _, res := range report.Results {
		if res.Status == "sent" {
			return true
		}
	}
	return false
}
