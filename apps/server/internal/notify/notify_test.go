package notify

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/config"
	"github.com/giakiet05/thesis/apps/server/internal/events"
	"github.com/gin-gonic/gin"
)

type memoryStore struct {
	mu       sync.Mutex
	settings Settings
}

func newMemoryStore(initial Settings) *memoryStore {
	return &memoryStore{settings: initial}
}

func (m *memoryStore) GetSettings(context.Context) (Settings, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	cp := m.settings
	cp.EmailRecipients = nonNilStrings(m.settings.EmailRecipients)
	cp.TelegramChatIDs = nonNilStrings(m.settings.TelegramChatIDs)
	cp.LastNotifiedTrends = make(map[string]string, len(m.settings.LastNotifiedTrends))
	for k, v := range m.settings.LastNotifiedTrends {
		cp.LastNotifiedTrends[k] = v
	}
	return cp, nil
}

func (m *memoryStore) UpdateSettings(_ context.Context, expectedRevision int64, update SettingsUpdate, updatedAt time.Time) (Settings, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.settings.Revision != expectedRevision {
		return Settings{}, ErrRevisionConflict
	}
	m.settings.EmailEnabled = update.EmailEnabled
	m.settings.EmailRecipients = nonNilStrings(update.EmailRecipients)
	m.settings.TelegramEnabled = update.TelegramEnabled
	m.settings.TelegramChatIDs = nonNilStrings(update.TelegramChatIDs)
	m.settings.OnAutoApprove = update.OnAutoApprove
	m.settings.OnAlerts = update.OnAlerts
	m.settings.OnNewTrend = update.OnNewTrend
	m.settings.Digest = update.Digest
	m.settings.Revision++
	m.settings.UpdatedAt = updatedAt.UTC()
	return m.settings, nil
}

func (m *memoryStore) RecordDelivery(_ context.Context, sentAt *time.Time, errText *string, errAt *time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if sentAt != nil {
		t := sentAt.UTC()
		m.settings.LastSentAt = &t
	}
	if errText != nil && *errText != "" {
		msg := *errText
		m.settings.LastError = &msg
		if errAt != nil {
			t := errAt.UTC()
			m.settings.LastErrorAt = &t
		}
	} else if sentAt != nil {
		m.settings.LastError = nil
		m.settings.LastErrorAt = nil
	}
	return nil
}

func (m *memoryStore) RecordDigestSlot(_ context.Context, slot time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	t := slot.UTC()
	m.settings.LastDigestSlot = &t
	return nil
}

func (m *memoryStore) RecordNotifiedTrends(_ context.Context, trends map[string]string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.settings.LastNotifiedTrends = make(map[string]string, len(trends))
	for k, v := range trends {
		m.settings.LastNotifiedTrends[k] = v
	}
	return nil
}

type fakeNotifier struct {
	channel    Channel
	configured bool
	err        error
	mu         sync.Mutex
	sent       []struct {
		recipients []string
		msg        Message
	}
}

func (f *fakeNotifier) Channel() Channel { return f.channel }
func (f *fakeNotifier) Configured() bool { return f.configured }
func (f *fakeNotifier) Send(_ context.Context, recipients []string, msg Message) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.err != nil {
		return f.err
	}
	f.sent = append(f.sent, struct {
		recipients []string
		msg        Message
	}{recipients: nonNilStrings(recipients), msg: msg})
	return nil
}

func (f *fakeNotifier) count() int {
	f.mu.Lock()
	defer f.mu.Unlock()
	return len(f.sent)
}

type stubReader struct {
	digest           DigestSummary
	pipelineFailure  map[string]*FailureAlert
	scraperFailure   map[string]*FailureAlert
	backupFailure    map[string]*FailureAlert
	liveRuns         map[string]bool
	pipelineSummary  map[string]*PipelineRunReportSummary
	openTrends       []TrendAlert
	cooledTrends     []TrendAlert
}

func (r *stubReader) BuildDigest(context.Context, time.Time) (DigestSummary, error) {
	return r.digest, nil
}
func (r *stubReader) GetPipelineFailure(_ context.Context, runID string) (*FailureAlert, error) {
	return r.pipelineFailure[runID], nil
}
func (r *stubReader) GetScraperFailure(_ context.Context, runID string) (*FailureAlert, error) {
	return r.scraperFailure[runID], nil
}
func (r *stubReader) GetBackupFailure(_ context.Context, runID string) (*FailureAlert, error) {
	return r.backupFailure[runID], nil
}
func (r *stubReader) IsLivePipelineRun(_ context.Context, runID string) (bool, error) {
	return r.liveRuns[runID], nil
}
func (r *stubReader) GetPipelineRunSummary(_ context.Context, runID string) (*PipelineRunReportSummary, error) {
	return r.pipelineSummary[runID], nil
}
func (r *stubReader) ListOpenTrends(context.Context) ([]TrendAlert, error) { return r.openTrends, nil }

func (r *stubReader) ListCooledTrends(_ context.Context, ids []string) ([]TrendAlert, error) {
	cooled := []TrendAlert{}
	for _, trend := range r.cooledTrends {
		if slices.Contains(ids, trend.ID) {
			cooled = append(cooled, trend)
		}
	}
	return cooled, nil
}

func testLogger() *slog.Logger {
	return slog.New(slog.NewTextHandler(io.Discard, nil))
}

func TestSettingsValidation(t *testing.T) {
	valid, err := (SettingsUpdate{
		EmailEnabled:    true,
		EmailRecipients: []string{" Admin@Example.com ", "admin@example.com", "ops@example.com"},
		TelegramEnabled: true,
		TelegramChatIDs: []string{"-1001234567890", "@trend_alerts", "-1001234567890"},
		Digest:          DigestSchedule{Enabled: true, AnchorTime: "08:00", IntervalMinutes: 1440, Timezone: "Asia/Ho_Chi_Minh"},
	}).NormalizeAndValidate()
	if err != nil {
		t.Fatalf("unexpected validation error: %v", err)
	}
	if len(valid.EmailRecipients) != 2 || len(valid.TelegramChatIDs) != 2 {
		t.Fatalf("expected deduplicated recipients, got emails=%v chats=%v", valid.EmailRecipients, valid.TelegramChatIDs)
	}

	cases := []SettingsUpdate{
		{EmailRecipients: []string{"not-an-email"}, Digest: DefaultSettings().Digest},
		{EmailRecipients: []string{"a@b.com\r\nBcc: evil@x.com"}, Digest: DefaultSettings().Digest},
		{TelegramChatIDs: []string{"invalid chat id"}, Digest: DefaultSettings().Digest},
		{Digest: DigestSchedule{Enabled: true, AnchorTime: "8:00", IntervalMinutes: 1440, Timezone: "Asia/Ho_Chi_Minh"}},
		{Digest: DigestSchedule{Enabled: true, AnchorTime: "08:00", IntervalMinutes: 15, Timezone: "Asia/Ho_Chi_Minh"}},
		{Digest: DigestSchedule{Enabled: true, AnchorTime: "08:00", IntervalMinutes: 1440, Timezone: "Local"}},
	}
	for i, tc := range cases {
		if _, err := tc.NormalizeAndValidate(); err == nil {
			t.Fatalf("case %d: expected validation error", i)
		}
	}
}

func TestEmailPayloadAndRetry(t *testing.T) {
	raw := string(buildEmailPayload("sender@example.com", []string{"a@example.com", "b@example.com"}, Message{
		Subject: "Cảnh báo trend mới",
		Body:    "Line 1\nLine 2",
	}))
	if !strings.Contains(raw, "From: sender@example.com\r\n") || !strings.Contains(raw, "To: a@example.com, b@example.com\r\n") {
		t.Fatalf("missing headers: %s", raw)
	}
	if !strings.Contains(raw, "=?utf-8?b?") {
		t.Fatalf("expected UTF-8 MIME-encoded subject: %s", raw)
	}
	if !strings.Contains(raw, "Line 1\r\nLine 2\r\n") {
		t.Fatalf("expected CRLF normalized body: %s", raw)
	}

	n := NewEmailNotifier(config.NotifyConfig{SMTPHost: "smtp.example.com", SMTPPort: 587, SMTPFrom: "sender@example.com"})
	n.retry = RetryOptions{MaxRetries: 2, BaseDelay: time.Millisecond}
	var calls int
	n.dialDirect = func(_ context.Context, _ string, _ string, _ []string, _ []byte) error {
		calls++
		if calls < 3 {
			return errors.New("temporary dial error")
		}
		return nil
	}
	if err := n.Send(context.Background(), []string{"a@example.com"}, Message{Subject: "Hi", Body: "Body"}); err != nil {
		t.Fatalf("expected third attempt to succeed, got %v", err)
	}
	if calls != 3 {
		t.Fatalf("expected 3 attempts, got %d", calls)
	}
}

func TestTelegramNotifierRetryChunkAndRedact(t *testing.T) {
	var attempts atomic.Int32
	var received []string
	var mu sync.Mutex
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !strings.HasSuffix(r.URL.Path, "/botsecret-token/sendMessage") {
			w.WriteHeader(http.StatusNotFound)
			return
		}
		n := attempts.Add(1)
		if n == 1 {
			w.WriteHeader(http.StatusTooManyRequests)
			_, _ = w.Write([]byte(`{"ok":false,"description":"Too Many Requests"}`))
			return
		}
		var payload struct {
			ChatID string `json:"chat_id"`
			Text   string `json:"text"`
		}
		_ = json.NewDecoder(r.Body).Decode(&payload)
		mu.Lock()
		received = append(received, payload.ChatID+":"+payload.Text)
		mu.Unlock()
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"ok":true}`))
	}))
	defer srv.Close()

	tg := NewTelegramNotifier(config.NotifyConfig{TelegramBotToken: "secret-token", RequestTimeout: 2 * time.Second}, srv.URL, srv.Client())
	tg.retry = RetryOptions{MaxRetries: 2, BaseDelay: time.Millisecond}

	longBody := strings.Repeat("trend item line\n", 320)
	if err := tg.Send(context.Background(), []string{"-100999"}, Message{Subject: "Title", Body: longBody}); err != nil {
		t.Fatalf("unexpected Telegram send error: %v", err)
	}
	if len(received) < 2 {
		t.Fatalf("expected long message to be split into >= 2 chunks, got %d", len(received))
	}
	if sanitizeToken("Post https://api.telegram.org/botsecret-token/sendMessage failed", "secret-token") != "Post https://api.telegram.org/bot[REDACTED]/sendMessage failed" {
		t.Fatalf("expected token to be redacted")
	}
}

func TestServiceSendTestAndAutoApprove(t *testing.T) {
	now := time.Date(2026, 12, 3, 1, 0, 0, 0, time.UTC)
	settings := DefaultSettings()
	settings.EmailEnabled = true
	settings.EmailRecipients = []string{"admin@example.com"}
	settings.TelegramEnabled = true
	settings.TelegramChatIDs = []string{"-100123"}

	store := newMemoryStore(settings)
	email := &fakeNotifier{channel: ChannelEmail, configured: true}
	telegram := &fakeNotifier{channel: ChannelTelegram, configured: false}
	svc, err := NewService(store, &stubReader{}, email, telegram, events.Nop{}, testLogger(), Options{
		Now:       func() time.Time { return now },
		PublicURL: "https://trend.example.com",
		EnvMode:   "production",
	})
	if err != nil {
		t.Fatal(err)
	}

	report, err := svc.SendTest(context.Background())
	if err != nil {
		t.Fatalf("SendTest failed: %v", err)
	}
	if len(report.Results) != 2 || report.Results[0].Status != "sent" || report.Results[1].Status != "skipped" {
		t.Fatalf("unexpected SendTest report: %+v", report)
	}
	if email.count() != 1 {
		t.Fatalf("expected 1 email sent, got %d", email.count())
	}

	autoReport := svc.NotifyAutoApprove(context.Background(), AutoApproveSummary{
		RunID:         "run-1",
		PendingRemain: 4,
		Approved: []AutoApproveItem{{
			ProposalID: "p1", Query: "concert ha noi", TopicID: "t1", TopicName: "Concert Ha Noi",
			Sources: []string{"FACEBOOK", "TIKTOK"}, Score: 88, Reason: "Specific event keyword", TTLHours: 24,
		}},
	})
	if !anySent(autoReport) || email.count() != 2 {
		t.Fatalf("expected auto-approve email sent, report=%+v", autoReport)
	}
	if !strings.Contains(email.sent[1].msg.Subject, "[TrendGi]") {
		t.Fatalf("expected TrendGi prefix in subject: %s", email.sent[1].msg.Subject)
	}
	if !strings.Contains(email.sent[1].msg.Body, "https://trend.example.com/admin/topics/t1") {
		t.Fatalf("expected topic link in auto-approve body: %s", email.sent[1].msg.Body)
	}
}

func TestServiceDigestGraceAndSchedule(t *testing.T) {
	settings := DefaultSettings()
	settings.EmailEnabled = true
	settings.EmailRecipients = []string{"admin@example.com"}
	settings.Digest = DigestSchedule{Enabled: true, AnchorTime: "08:00", IntervalMinutes: 1440, Timezone: "Asia/Ho_Chi_Minh"}
	store := newMemoryStore(settings)
	email := &fakeNotifier{channel: ChannelEmail, configured: true}
	reader := &stubReader{digest: DigestSummary{
		PostsLast24h: 1042, PostsPrev24h: 900,
		Scrapers: []DigestScraperActivity{
			{Source: "facebook", Posts24h: 374, Runs24h: 2, LatestStatus: "COMPLETED", LatestHealth: "HEALTHY"},
			{Source: "threads", Posts24h: 0, Runs24h: 0, LatestStatus: "COMPLETED", LatestHealth: "HEALTHY"},
		},
		LatestRunID: "run-9", LatestRunStatus: "COMPLETED", ActiveTopics: 12, OpenTrends: 3, EmergingTrends: 1, RisingTrends: 1, FallingTrends: 1,
		TopTrends:      []DigestTopicTrend{{ID: "tr1", Title: "Event A", Status: "FALLING", Posts24h: 1204}},
		ActiveKeywords: 15, ActivatedKeywords24h: 4, ArchivedKeywords24h: 2, PendingProposals: 3,
		LatestBackupStatus: "SUCCEEDED",
	}}

	// 15:00 local (08:00 UTC) with nil LastDigestSlot: outside 15m grace -> watermark without sending stale digest.
	current := time.Date(2026, 12, 3, 8, 0, 0, 0, time.UTC)
	svc, _ := NewService(store, reader, email, nil, events.Nop{}, testLogger(), Options{
		Now: func() time.Time { return current },
	})
	svc.checkDigestOnce(context.Background())
	if email.count() != 0 {
		t.Fatalf("expected first activation far past slot to skip stale digest")
	}
	loaded, _ := store.GetSettings(context.Background())
	if loaded.LastDigestSlot == nil {
		t.Fatalf("expected watermark slot to be recorded")
	}

	// Next day 08:02 local (01:02 UTC): should send once.
	current = time.Date(2026, 12, 4, 1, 2, 0, 0, time.UTC)
	svc.checkDigestOnce(context.Background())
	svc.checkDigestOnce(context.Background())
	if email.count() != 1 {
		t.Fatalf("expected digest to be sent exactly once for the new slot, got %d", email.count())
	}
	if !strings.Contains(email.sent[0].msg.Subject, "[TrendGi]") || !strings.Contains(email.sent[0].msg.Body, "Total posts: 1,042 (+16% vs prev 24h)") || !strings.Contains(email.sent[0].msg.Body, "THREADS: 0 posts (0 runs) [WARN]") || !strings.Contains(email.sent[0].msg.Body, "Open trends: 3 (EMERGING: 1, RISING: 1, FALLING: 1)") || !strings.Contains(email.sent[0].msg.Body, "Latest: SUCCEEDED") {
		t.Fatalf("unexpected digest message: subject=%q body=%s", email.sent[0].msg.Subject, email.sent[0].msg.Body)
	}
}

func TestServiceFailureCooldownAndNewTrendDedup(t *testing.T) {
	settings := DefaultSettings()
	settings.TelegramEnabled = true
	settings.TelegramChatIDs = []string{"-100555"}
	settings.OnAlerts = true
	settings.OnNewTrend = true
	store := newMemoryStore(settings)
	tg := &fakeNotifier{channel: ChannelTelegram, configured: true}
	reader := &stubReader{
		pipelineFailure: map[string]*FailureAlert{
			"p-fail-1": {Kind: "pipeline", RunID: "p-fail-1", Status: "FAILED", FailedStep: "CLUSTER_TOPICS", Message: "OOM"},
			"p-fail-2": {Kind: "pipeline", RunID: "p-fail-2", Status: "FAILED", FailedStep: "CLUSTER_TOPICS", Message: "OOM again"},
		},
		scraperFailure: map[string]*FailureAlert{
			"s-auth-1": {Kind: "scraper", RunID: "s-auth-1", Source: "FACEBOOK", Status: "AUTH_REQUIRED", Message: "Cookie expired"},
		},
		liveRuns: map[string]bool{"p-ok-1": true, "p-ok-2": true},
		openTrends: []TrendAlert{
			{ID: "tr1", TopicID: "tp1", Title: "Story 1", Status: "RISING", Summary: "Growing fast", Posts24h: 52},
		},
	}

	current := time.Date(2026, 12, 3, 2, 0, 0, 0, time.UTC)
	svc, _ := NewService(store, reader, nil, tg, events.Nop{}, testLogger(), Options{
		Now:           func() time.Time { return current },
		AlertCooldown: 60 * time.Minute,
	})

	// Pipeline failure 1 sends; pipeline failure 2 within 60m is suppressed; scraper failure on a distinct key still sends.
	svc.handleEvent(context.Background(), events.Event{Type: events.TypePipelineRun, ID: "p-fail-1", Status: "FAILED"})
	svc.handleEvent(context.Background(), events.Event{Type: events.TypePipelineRun, ID: "p-fail-2", Status: "FAILED"})
	svc.handleEvent(context.Background(), events.Event{Type: events.TypeScraperRun, ID: "s-auth-1", Source: "FACEBOOK", Status: "COMPLETED"})
	if tg.count() != 2 {
		t.Fatalf("expected 2 alerts (1 pipeline + 1 scraper), got %d", tg.count())
	}

	// After 61 minutes cooldown expires.
	current = current.Add(61 * time.Minute)
	svc.handleEvent(context.Background(), events.Event{Type: events.TypePipelineRun, ID: "p-fail-2", Status: "FAILED"})
	if tg.count() != 3 {
		t.Fatalf("expected alert after cooldown expiry, got %d", tg.count())
	}

	// A trend is announced once when it opens and once when it ends; a change of direction stays silent.
	complete := func(runID string) {
		svc.handleEvent(context.Background(), events.Event{Type: events.TypePipelineRun, ID: runID, Status: "COMPLETED"})
	}
	complete("p-ok-1")
	complete("p-ok-2")
	if last := tg.sent[len(tg.sent)-1].msg; tg.count() != 4 || !strings.Contains(last.Subject, "New trend: Story 1") || !strings.Contains(last.Body, "[RISING, 52 posts in 24h] Story 1") {
		t.Fatalf("expected single new-trend notification, got %d: %+v", tg.count(), last)
	}
	reader.openTrends[0].Status = "FALLING"
	complete("p-ok-2")
	if tg.count() != 4 {
		t.Fatalf("a falling trend must not notify again, got %d", tg.count())
	}
	reader.openTrends = nil
	reader.cooledTrends = []TrendAlert{{ID: "tr1", TopicID: "tp1", Title: "Story 1", Status: "ENDED", PeakPosts: 61}}
	complete("p-ok-1")
	complete("p-ok-2")
	if last := tg.sent[len(tg.sent)-1].msg; tg.count() != 5 || !strings.Contains(last.Subject, "Trend ended: Story 1") || !strings.Contains(last.Body, "peak 61 posts") {
		t.Fatalf("expected one ended-trend notification, got %d: %+v", tg.count(), last)
	}
	// A trend an admin dismissed leaves the dedup map without a message.
	reader.openTrends = []TrendAlert{{ID: "tr2", Title: "Story 2", Status: "RISING"}}
	complete("p-ok-1")
	reader.openTrends = nil
	complete("p-ok-2")
	if tg.count() != 6 || len(store.settings.LastNotifiedTrends) != 0 {
		t.Fatalf("dismissed trend: %d messages, map %v", tg.count(), store.settings.LastNotifiedTrends)
	}
}

func TestHandlerHTTPContract(t *testing.T) {
	gin.SetMode(gin.TestMode)
	store := newMemoryStore(DefaultSettings())
	email := &fakeNotifier{channel: ChannelEmail, configured: true}
	svc, _ := NewService(store, &stubReader{}, email, nil, events.Nop{}, testLogger(), Options{})
	handler, err := NewHandler(svc, testLogger())
	if err != nil {
		t.Fatal(err)
	}
	router := gin.New()
	if err := RegisterRoutes(router.Group("/api/v1/admin/notifications"), handler); err != nil {
		t.Fatal(err)
	}

	// GET settings
	rec := httptest.NewRecorder()
	router.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/api/v1/admin/notifications/settings", nil))
	if rec.Code != http.StatusOK {
		t.Fatalf("GET status = %d, body = %s", rec.Code, rec.Body.String())
	}

	// PUT settings (revision 0 -> 1)
	putBody := `{"expected_revision":0,"email_enabled":true,"email_recipients":["ops@example.com"],"telegram_enabled":false,"telegram_chat_ids":[],"on_auto_approve":true,"on_alerts":true,"on_new_trend":false,"digest":{"enabled":true,"anchor_time":"08:30","interval_minutes":1440,"timezone":"Asia/Ho_Chi_Minh"}}`
	rec = httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodPut, "/api/v1/admin/notifications/settings", bytes.NewBufferString(putBody))
	req.Header.Set("Content-Type", "application/json")
	router.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("PUT status = %d, body = %s", rec.Code, rec.Body.String())
	}

	// PUT with stale revision -> 409
	rec = httptest.NewRecorder()
	req = httptest.NewRequest(http.MethodPut, "/api/v1/admin/notifications/settings", bytes.NewBufferString(putBody))
	req.Header.Set("Content-Type", "application/json")
	router.ServeHTTP(rec, req)
	if rec.Code != http.StatusConflict {
		t.Fatalf("expected 409 on stale revision, got %d: %s", rec.Code, rec.Body.String())
	}

	// PUT invalid email -> 422
	badBody := `{"expected_revision":1,"email_enabled":true,"email_recipients":["bad"],"telegram_enabled":false,"telegram_chat_ids":[],"on_auto_approve":true,"on_alerts":true,"on_new_trend":false,"digest":{"enabled":true,"anchor_time":"08:30","interval_minutes":1440,"timezone":"Asia/Ho_Chi_Minh"}}`
	rec = httptest.NewRecorder()
	req = httptest.NewRequest(http.MethodPut, "/api/v1/admin/notifications/settings", bytes.NewBufferString(badBody))
	req.Header.Set("Content-Type", "application/json")
	router.ServeHTTP(rec, req)
	if rec.Code != http.StatusUnprocessableEntity {
		t.Fatalf("expected 422 on invalid email, got %d: %s", rec.Code, rec.Body.String())
	}

	// POST test -> 200 and sends email
	rec = httptest.NewRecorder()
	router.ServeHTTP(rec, httptest.NewRequest(http.MethodPost, "/api/v1/admin/notifications/test", nil))
	if rec.Code != http.StatusOK || email.count() != 1 {
		t.Fatalf("POST test status = %d, email count = %d, body = %s", rec.Code, email.count(), rec.Body.String())
	}

	// POST digest -> 200 and sends digest email
	rec = httptest.NewRecorder()
	router.ServeHTTP(rec, httptest.NewRequest(http.MethodPost, "/api/v1/admin/notifications/digest", nil))
	if rec.Code != http.StatusOK || email.count() != 2 {
		t.Fatalf("POST digest status = %d, email count = %d, body = %s", rec.Code, email.count(), rec.Body.String())
	}
}
