package publication

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"strings"
	"sync"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/auth"
	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/gin-gonic/gin"
	"github.com/google/uuid"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

const (
	feedbackCollection = "public_feedback"
	trafficCollection  = "public_traffic"

	onlineWindow        = 3 * time.Minute
	viewDedupWindow     = 5 * time.Minute
	trafficCacheTTL     = 30 * time.Second
	feedbackShortWindow = 15 * time.Minute
	feedbackShortLimit  = 3
	feedbackDailyWindow = 24 * time.Hour
	feedbackDailyLimit  = 10
	minSubmitElapsedMs  = 2000
	maxFeedbackRunes    = 1000
	minFeedbackRunes    = 10
	maxFeedbackBody     = 8192
	maxTrafficBody      = 2048
)

// FeedbackCategory enumerates the allowed user feedback categories.
type FeedbackCategory string

const (
	FeedbackSuggestion FeedbackCategory = "SUGGESTION"
	FeedbackBug        FeedbackCategory = "BUG"
	FeedbackContent    FeedbackCategory = "CONTENT"
	FeedbackOther      FeedbackCategory = "OTHER"
)

// FeedbackStatus enumerates the admin review status of a user feedback item.
type FeedbackStatus string

const (
	FeedbackStatusNew      FeedbackStatus = "NEW"
	FeedbackStatusResolved FeedbackStatus = "RESOLVED"
	FeedbackStatusArchived FeedbackStatus = "ARCHIVED"
)

// FeedbackItem is one persisted user feedback submission shown on the admin dashboard.
type FeedbackItem struct {
	ID         string           `json:"id" bson:"_id"`
	Category   FeedbackCategory `json:"category" bson:"category"`
	Message    string           `json:"message" bson:"message"`
	PagePath   string           `json:"page_path" bson:"page_path"`
	Status     FeedbackStatus   `json:"status" bson:"status"`
	IPHash     string           `json:"-" bson:"ip_hash"`
	CreatedAt  time.Time        `json:"created_at" bson:"created_at"`
	ResolvedAt *time.Time       `json:"resolved_at,omitempty" bson:"resolved_at,omitempty"`
	ResolvedBy *string          `json:"resolved_by,omitempty" bson:"resolved_by,omitempty"`
}

// FeedbackListResponse bundles admin feedback items with per-status summary counts.
type FeedbackListResponse struct {
	Items         []FeedbackItem `json:"items"`
	Total         int            `json:"total"`
	NewCount      int            `json:"new_count"`
	ResolvedCount int            `json:"resolved_count"`
}

// TrafficStats reports live active visitors and accumulated daily/monthly views.
type TrafficStats struct {
	Online     int   `json:"online"`
	TodayViews int64 `json:"today_views"`
	MonthViews int64 `json:"month_views"`
}

// DailyTrafficRow is one Vietnam calendar day's recorded pageviews.
type DailyTrafficRow struct {
	Date  string `json:"date" bson:"_id"`
	Month string `json:"month" bson:"month"`
	Views int64  `json:"views" bson:"views"`
}

// MonthlyTrafficRow aggregates recorded pageviews for one Vietnam calendar month.
type MonthlyTrafficRow struct {
	Month string `json:"month"`
	Views int64  `json:"views"`
	Days  int    `json:"days"`
}

// AdminTrafficReport bundles live online count with daily and monthly history for the Admin Dashboard.
type AdminTrafficReport struct {
	Online     int                 `json:"online"`
	TodayViews int64               `json:"today_views"`
	MonthViews int64               `json:"month_views"`
	TotalViews int64               `json:"total_views"`
	Daily      []DailyTrafficRow   `json:"daily"`
	Monthly    []MonthlyTrafficRow `json:"monthly"`
}

type trafficPingRequest struct {
	SessionID string `json:"session_id"`
	Path      string `json:"path"`
	Pageview  bool   `json:"pageview"`
}

type feedbackSubmitRequest struct {
	Category       string `json:"category"`
	Message        string `json:"message"`
	PagePath       string `json:"page_path"`
	Website        string `json:"website"`
	ElapsedMs      int64  `json:"elapsed_ms"`
	TurnstileToken string `json:"turnstile_token"`
}

type feedbackStatusRequest struct {
	Status string `json:"status"`
}

// CommunityStore persists public feedback and daily traffic counters in MongoDB.
type CommunityStore interface {
	InsertFeedback(ctx context.Context, item FeedbackItem) error
	ListFeedback(ctx context.Context, status string, limit int64) ([]FeedbackItem, error)
	UpdateFeedbackStatus(ctx context.Context, id string, status FeedbackStatus, actor string, now time.Time) (FeedbackItem, error)
	IncrementTraffic(ctx context.Context, day, month string, now time.Time) error
	ReadTrafficTotals(ctx context.Context, day, month string) (todayViews int64, monthViews int64, err error)
	ReadTrafficHistory(ctx context.Context, limit int64) ([]DailyTrafficRow, error)
}

// MongoCommunityStore implements CommunityStore against MongoDB.
type MongoCommunityStore struct {
	db *mongo.Database
}

// NewMongoCommunityStore builds a MongoDB-backed CommunityStore.
func NewMongoCommunityStore(db *mongo.Database) *MongoCommunityStore {
	return &MongoCommunityStore{db: db}
}

// InsertFeedback saves a new public feedback item.
func (s *MongoCommunityStore) InsertFeedback(ctx context.Context, item FeedbackItem) error {
	_, err := s.db.Collection(feedbackCollection).InsertOne(ctx, item)
	if err != nil {
		return unavailable("insert public feedback", err)
	}
	return nil
}

// ListFeedback returns stored feedback items newest first, optionally filtered by status.
func (s *MongoCommunityStore) ListFeedback(ctx context.Context, status string, limit int64) ([]FeedbackItem, error) {
	filter := bson.M{}
	if status != "" {
		filter["status"] = status
	}
	cursor, err := s.db.Collection(feedbackCollection).Find(
		ctx,
		filter,
		options.Find().SetSort(bson.D{{Key: "created_at", Value: -1}}).SetLimit(limit),
	)
	if err != nil {
		return nil, unavailable("list public feedback", err)
	}
	items := []FeedbackItem{}
	if err := cursor.All(ctx, &items); err != nil {
		return nil, unavailable("decode public feedback", err)
	}
	return items, nil
}

// UpdateFeedbackStatus updates a feedback item's status and records who resolved it.
func (s *MongoCommunityStore) UpdateFeedbackStatus(ctx context.Context, id string, status FeedbackStatus, actor string, now time.Time) (FeedbackItem, error) {
	setFields := bson.M{"status": status}
	unsetFields := bson.M{}
	switch status {
	case FeedbackStatusResolved:
		setFields["resolved_at"] = now
		setFields["resolved_by"] = actor
	case FeedbackStatusNew:
		unsetFields["resolved_at"] = ""
		unsetFields["resolved_by"] = ""
	}
	update := bson.M{"$set": setFields}
	if len(unsetFields) > 0 {
		update["$unset"] = unsetFields
	}
	var updated FeedbackItem
	err := s.db.Collection(feedbackCollection).FindOneAndUpdate(
		ctx,
		bson.M{"_id": id},
		update,
		options.FindOneAndUpdate().SetReturnDocument(options.After),
	).Decode(&updated)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return FeedbackItem{}, ErrTopicNotFound
	}
	if err != nil {
		return FeedbackItem{}, unavailable("update public feedback status", err)
	}
	return updated, nil
}

// IncrementTraffic atomically adds one view to the Vietnam-day traffic bucket.
func (s *MongoCommunityStore) IncrementTraffic(ctx context.Context, day, month string, now time.Time) error {
	_, err := s.db.Collection(trafficCollection).UpdateOne(
		ctx,
		bson.M{"_id": day},
		bson.M{
			"$inc":         bson.M{"views": 1},
			"$set":         bson.M{"updated_at": now},
			"$setOnInsert": bson.M{"month": month},
		},
		options.UpdateOne().SetUpsert(true),
	)
	if err != nil {
		return unavailable("increment public traffic", err)
	}
	return nil
}

// ReadTrafficTotals reads today's view count and sums every day in the current Vietnam calendar month.
func (s *MongoCommunityStore) ReadTrafficTotals(ctx context.Context, day, month string) (int64, int64, error) {
	cursor, err := s.db.Collection(trafficCollection).Find(
		ctx,
		bson.M{"month": month},
		options.Find().SetProjection(bson.M{"_id": 1, "views": 1}),
	)
	if err != nil {
		return 0, 0, unavailable("read public traffic totals", err)
	}
	var rows []struct {
		ID    string `bson:"_id"`
		Views int64  `bson:"views"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return 0, 0, unavailable("decode public traffic totals", err)
	}
	var todayViews, monthViews int64
	for _, row := range rows {
		monthViews += row.Views
		if row.ID == day {
			todayViews = row.Views
		}
	}
	return todayViews, monthViews, nil
}

// ReadTrafficHistory returns daily traffic rows newest first, up to limit days.
func (s *MongoCommunityStore) ReadTrafficHistory(ctx context.Context, limit int64) ([]DailyTrafficRow, error) {
	cursor, err := s.db.Collection(trafficCollection).Find(
		ctx,
		bson.M{},
		options.Find().SetSort(bson.D{{Key: "_id", Value: -1}}).SetLimit(limit).SetProjection(bson.M{"_id": 1, "month": 1, "views": 1}),
	)
	if err != nil {
		return nil, unavailable("read public traffic history", err)
	}
	rows := []DailyTrafficRow{}
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, unavailable("decode public traffic history", err)
	}
	for i := range rows {
		if rows[i].Month == "" && len(rows[i].Date) >= 7 {
			rows[i].Month = rows[i].Date[:7]
		}
	}
	return rows, nil
}

// CommunityService coordinates public feedback (with anti-spam/anti-abuse guards) and live traffic counters.
type CommunityService struct {
	store           CommunityStore
	logger          *slog.Logger
	now             func() time.Time
	turnstileSecret string

	mu            sync.Mutex
	sessions      map[string]time.Time
	recentViews   map[string]time.Time
	rateLog       map[string][]time.Time
	cachedDay     string
	cachedToday   int64
	cachedMonth   int64
	cachedAt      time.Time
}

// NewCommunityService creates a CommunityService backed by the given MongoDB database.
func NewCommunityService(db *mongo.Database, logger *slog.Logger) *CommunityService {
	return NewCommunityServiceWithStore(NewMongoCommunityStore(db), logger)
}

// NewCommunityServiceWithStore creates a CommunityService with an injectable store for testing.
func NewCommunityServiceWithStore(store CommunityStore, logger *slog.Logger) *CommunityService {
	return &CommunityService{
		store:           store,
		logger:          logger,
		now:             time.Now,
		turnstileSecret: strings.TrimSpace(os.Getenv("TURNSTILE_SECRET_KEY")),
		sessions:        map[string]time.Time{},
		recentViews:     map[string]time.Time{},
		rateLog:         map[string][]time.Time{},
	}
}

var (
	sessionIDPattern  = regexp.MustCompile(`^[a-zA-Z0-9_-]{8,64}$`)
	botUserAgentTerms = []string{
		"bot", "crawl", "spider", "slurp", "curl", "wget", "python", "headless",
		"lighthouse", "uptime", "monitor", "facebookexternalhit", "telegrambot", "whatsapp",
	}
	validFeedbackCategories = map[FeedbackCategory]bool{
		FeedbackSuggestion: true,
		FeedbackBug:        true,
		FeedbackContent:    true,
		FeedbackOther:      true,
	}
	validFeedbackStatuses = map[FeedbackStatus]bool{
		FeedbackStatusNew:      true,
		FeedbackStatusResolved: true,
		FeedbackStatusArchived: true,
	}
)

// isBotUserAgent reports whether a User-Agent belongs to a crawler or automated probe.
func isBotUserAgent(ua string) bool {
	lower := strings.ToLower(strings.TrimSpace(ua))
	if lower == "" {
		return true
	}
	for _, term := range botUserAgentTerms {
		if strings.Contains(lower, term) {
			return true
		}
	}
	return false
}

// hashIP produces a salted SHA-256 hex digest of a client IP so raw IPs are never stored.
func hashIP(ip string) string {
	sum := sha256.Sum256([]byte("trendgi-feedback:" + strings.TrimSpace(ip)))
	return hex.EncodeToString(sum[:])
}

// extractClientIP resolves the visitor IP behind Cloudflare or reverse proxies.
func extractClientIP(c *gin.Context) string {
	if cf := strings.TrimSpace(c.GetHeader("CF-Connecting-IP")); cf != "" {
		return cf
	}
	if xff := strings.TrimSpace(c.GetHeader("X-Forwarded-For")); xff != "" {
		parts := strings.Split(xff, ",")
		if first := strings.TrimSpace(parts[0]); first != "" {
			return first
		}
	}
	return c.ClientIP()
}

// Ping records an active visitor session and optionally counts one deduplicated pageview.
//
// @param sessionID browser sessionStorage random ID.
// @param path visited URL path.
// @param pageview true on initial page load, false on 60s keep-alive heartbeats.
// @param userAgent HTTP User-Agent used to exclude bots.
// @returns current online, today and monthly counts.
func (s *CommunityService) Ping(ctx context.Context, sessionID, path string, pageview bool, userAgent string) (TrafficStats, error) {
	now := s.now()
	vnNow := now.In(vietnam)
	day := vnNow.Format("2006-01-02")
	month := vnNow.Format("2006-01")

	shouldRecordView := false
	if !isBotUserAgent(userAgent) && sessionIDPattern.MatchString(sessionID) {
		s.mu.Lock()
		s.pruneLocked(now)
		s.sessions[sessionID] = now
		if pageview {
			cleanPath := sanitizePath(path)
			dedupKey := sessionID + "|" + cleanPath
			if last, ok := s.recentViews[dedupKey]; !ok || now.Sub(last) >= viewDedupWindow {
				s.recentViews[dedupKey] = now
				shouldRecordView = true
			}
		}
		s.mu.Unlock()
	}

	if shouldRecordView && s.store != nil {
		if err := s.store.IncrementTraffic(ctx, day, month, now); err != nil {
			s.logger.WarnContext(ctx, "increment public traffic failed", "error", err)
		} else {
			s.mu.Lock()
			if s.cachedDay == day {
				s.cachedToday++
				s.cachedMonth++
			}
			s.mu.Unlock()
		}
	}
	return s.Stats(ctx)
}

// Stats returns the current live online count and today/month view totals.
func (s *CommunityService) Stats(ctx context.Context) (TrafficStats, error) {
	now := s.now()
	vnNow := now.In(vietnam)
	day := vnNow.Format("2006-01-02")
	month := vnNow.Format("2006-01")

	s.mu.Lock()
	s.pruneLocked(now)
	online := len(s.sessions)
	cacheValid := s.cachedDay == day && now.Sub(s.cachedAt) < trafficCacheTTL
	todayViews := s.cachedToday
	monthViews := s.cachedMonth
	s.mu.Unlock()

	if !cacheValid && s.store != nil {
		tViews, mViews, err := s.store.ReadTrafficTotals(ctx, day, month)
		if err != nil {
			return TrafficStats{Online: online, TodayViews: todayViews, MonthViews: monthViews}, nil
		}
		s.mu.Lock()
		s.cachedDay = day
		s.cachedToday = tViews
		s.cachedMonth = mViews
		s.cachedAt = now
		todayViews = tViews
		monthViews = mViews
		s.mu.Unlock()
	}
	return TrafficStats{Online: online, TodayViews: todayViews, MonthViews: monthViews}, nil
}

// pruneLocked removes expired sessions and view-dedup keys; caller must hold s.mu.
func (s *CommunityService) pruneLocked(now time.Time) {
	for id, ts := range s.sessions {
		if now.Sub(ts) > onlineWindow {
			delete(s.sessions, id)
		}
	}
	for key, ts := range s.recentViews {
		if now.Sub(ts) > viewDedupWindow {
			delete(s.recentViews, key)
		}
	}
}

// sanitizePath accepts only internal relative paths up to 200 characters.
func sanitizePath(raw string) string {
	trimmed := strings.TrimSpace(raw)
	if !strings.HasPrefix(trimmed, "/") {
		return "/"
	}
	if len(trimmed) > 200 {
		return trimmed[:200]
	}
	return trimmed
}

// checkRateLimit enforces both short-window and 24-hour per-IP submission limits.
func (s *CommunityService) checkRateLimit(ipHash string, now time.Time) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	prev := s.rateLog[ipHash]
	kept := make([]time.Time, 0, len(prev)+1)
	shortCount := 0
	for _, ts := range prev {
		if now.Sub(ts) <= feedbackDailyWindow {
			kept = append(kept, ts)
			if now.Sub(ts) <= feedbackShortWindow {
				shortCount++
			}
		}
	}
	if shortCount >= feedbackShortLimit || len(kept) >= feedbackDailyLimit {
		s.rateLog[ipHash] = kept
		return false
	}
	s.rateLog[ipHash] = append(kept, now)
	return true
}

// verifyTurnstile validates an optional Cloudflare Turnstile token when TURNSTILE_SECRET_KEY is configured.
func (s *CommunityService) verifyTurnstile(ctx context.Context, token, ip string) error {
	if s.turnstileSecret == "" {
		return nil
	}
	if strings.TrimSpace(token) == "" {
		return errors.New("missing turnstile token")
	}
	form := url.Values{}
	form.Set("secret", s.turnstileSecret)
	form.Set("response", token)
	if ip != "" {
		form.Set("remoteip", ip)
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, "https://challenges.cloudflare.com/turnstile/v0/siteverify", strings.NewReader(form.Encode()))
	if err != nil {
		return fmt.Errorf("build turnstile request: %w", err)
	}
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	client := &http.Client{Timeout: 5 * time.Second}
	resp, err := client.Do(req)
	if err != nil {
		return fmt.Errorf("verify turnstile: %w", err)
	}
	defer func() { _ = resp.Body.Close() }()
	var parsed struct {
		Success bool `json:"success"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&parsed); err != nil {
		return fmt.Errorf("decode turnstile response: %w", err)
	}
	if !parsed.Success {
		return errors.New("turnstile verification rejected")
	}
	return nil
}

// SubmitFeedback validates, rate-limits, and persists one public feedback submission.
//
// @returns accepted=true even on honeypot triggers (silent drop), plus an HTTP status code and error message when rejected.
func (s *CommunityService) SubmitFeedback(ctx context.Context, req feedbackSubmitRequest, clientIP string) (int, string, error) {
	// Layer 2a: honeypot field filled by a bot -> silently drop with 200 OK.
	if strings.TrimSpace(req.Website) != "" {
		return http.StatusOK, "", nil
	}
	// Layer 2b: minimum human fill time.
	if req.ElapsedMs < minSubmitElapsedMs {
		return http.StatusBadRequest, "Vui lòng chờ vài giây trước khi gửi góp ý.", nil
	}
	// Layer 3: strict payload validation.
	cat := FeedbackCategory(strings.ToUpper(strings.TrimSpace(req.Category)))
	if !validFeedbackCategories[cat] {
		cat = FeedbackOther
	}
	msg := strings.TrimSpace(req.Message)
	runeCount := len([]rune(msg))
	if runeCount < minFeedbackRunes || runeCount > maxFeedbackRunes {
		return http.StatusBadRequest, fmt.Sprintf("Nội dung góp ý cần từ %d đến %d ký tự.", minFeedbackRunes, maxFeedbackRunes), nil
	}
	// Layer 4: optional Cloudflare Turnstile verification.
	if err := s.verifyTurnstile(ctx, req.TurnstileToken, clientIP); err != nil {
		return http.StatusBadRequest, "Xác thực chống spam không hợp lệ, vui lòng thử lại.", nil
	}
	// Layer 1: per-IP sliding-window rate limiting.
	now := s.now()
	ipHash := hashIP(clientIP)
	if !s.checkRateLimit(ipHash, now) {
		return http.StatusTooManyRequests, "Bạn đã gửi quá nhiều góp ý trong thời gian ngắn. Vui lòng thử lại sau ít phút.", nil
	}
	item := FeedbackItem{
		ID:        uuid.NewString(),
		Category:  cat,
		Message:   msg,
		PagePath:  sanitizePath(req.PagePath),
		Status:    FeedbackStatusNew,
		IPHash:    ipHash,
		CreatedAt: now.UTC(),
	}
	if err := s.store.InsertFeedback(ctx, item); err != nil {
		return http.StatusServiceUnavailable, "Hệ thống đang bận, vui lòng thử lại sau.", err
	}
	return http.StatusCreated, "", nil
}

// ListFeedback returns all feedback items for the admin dashboard alongside status counts.
func (s *CommunityService) ListFeedback(ctx context.Context, status string) (FeedbackListResponse, error) {
	all, err := s.store.ListFeedback(ctx, "", 200)
	if err != nil {
		return FeedbackListResponse{}, err
	}
	resp := FeedbackListResponse{Items: []FeedbackItem{}, Total: len(all)}
	for _, item := range all {
		switch item.Status {
		case FeedbackStatusNew:
			resp.NewCount++
		case FeedbackStatusResolved:
			resp.ResolvedCount++
		}
		if status == "" || string(item.Status) == status {
			resp.Items = append(resp.Items, item)
		}
	}
	return resp, nil
}

// UpdateFeedbackStatus marks a feedback item as NEW, RESOLVED, or ARCHIVED.
func (s *CommunityService) UpdateFeedbackStatus(ctx context.Context, id string, status FeedbackStatus, actor string) (FeedbackItem, error) {
	if !validFeedbackStatuses[status] {
		return FeedbackItem{}, fmt.Errorf("%w: invalid feedback status", ErrInvalidAction)
	}
	return s.store.UpdateFeedbackStatus(ctx, id, status, actor, s.now().UTC())
}

// AdminTraffic returns live online count alongside daily and monthly view totals for the admin dashboard.
func (s *CommunityService) AdminTraffic(ctx context.Context) (AdminTrafficReport, error) {
	live, err := s.Stats(ctx)
	if err != nil {
		return AdminTrafficReport{}, err
	}
	report := AdminTrafficReport{
		Online:     live.Online,
		TodayViews: live.TodayViews,
		MonthViews: live.MonthViews,
		Daily:      []DailyTrafficRow{},
		Monthly:    []MonthlyTrafficRow{},
	}
	if s.store == nil {
		return report, nil
	}
	rows, err := s.store.ReadTrafficHistory(ctx, 365)
	if err != nil {
		return AdminTrafficReport{}, err
	}
	monthIdx := map[string]int{}
	for _, row := range rows {
		report.TotalViews += row.Views
		if len(report.Daily) < 60 {
			report.Daily = append(report.Daily, row)
		}
		month := row.Month
		if month == "" && len(row.Date) >= 7 {
			month = row.Date[:7]
		}
		if idx, ok := monthIdx[month]; ok {
			report.Monthly[idx].Views += row.Views
			report.Monthly[idx].Days++
		} else {
			monthIdx[month] = len(report.Monthly)
			report.Monthly = append(report.Monthly, MonthlyTrafficRow{Month: month, Views: row.Views, Days: 1})
		}
	}
	return report, nil
}

// SetCommunity attaches the optional CommunityService (feedback & traffic) to the publication handler.
func (h *Handler) SetCommunity(community *CommunityService) {
	h.community = community
}

// trafficStats serves GET /api/public/v1/traffic.
func (h *Handler) trafficStats(c *gin.Context) {
	c.Header("Cache-Control", "no-store")
	if h.community == nil {
		httpserver.WriteSuccess(c, http.StatusOK, TrafficStats{})
		return
	}
	stats, err := h.community.Stats(c.Request.Context())
	if err != nil {
		h.fail(c, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, stats)
}

// trafficPing serves POST /api/public/v1/traffic/ping.
func (h *Handler) trafficPing(c *gin.Context) {
	c.Header("Cache-Control", "no-store")
	if h.community == nil {
		httpserver.WriteSuccess(c, http.StatusOK, TrafficStats{})
		return
	}
	c.Request.Body = http.MaxBytesReader(c.Writer, c.Request.Body, maxTrafficBody)
	var req trafficPingRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		invalidQuery(c, "invalid traffic payload.")
		return
	}
	stats, err := h.community.Ping(c.Request.Context(), req.SessionID, req.Path, req.Pageview, c.GetHeader("User-Agent"))
	if err != nil {
		h.fail(c, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, stats)
}

// submitFeedback serves POST /api/public/v1/feedback.
func (h *Handler) submitFeedback(c *gin.Context) {
	c.Header("Cache-Control", "no-store")
	if h.community == nil {
		httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable, "Feedback service unavailable.", nil)
		return
	}
	c.Request.Body = http.MaxBytesReader(c.Writer, c.Request.Body, maxFeedbackBody)
	var req feedbackSubmitRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeValidationFailed, "Dữ liệu góp ý không hợp lệ.", nil)
		return
	}
	status, msg, err := h.community.SubmitFeedback(c.Request.Context(), req, extractClientIP(c))
	if err != nil {
		h.logger.ErrorContext(c.Request.Context(), "public feedback failed", "error", err)
	}
	if status >= 400 {
		code := httpserver.ErrorCodeValidationFailed
		if status == http.StatusTooManyRequests {
			code = httpserver.ErrorCode("RATE_LIMITED")
		} else if status >= 500 {
			code = httpserver.ErrorCodeDatabaseUnavailable
		}
		httpserver.WriteError(c, status, code, msg, nil)
		return
	}
	httpserver.WriteSuccess(c, status, map[string]bool{"accepted": true})
}

// adminListFeedback serves GET /api/v1/admin/publication/feedback?status=.
func (h *Handler) adminListFeedback(c *gin.Context) {
	if h.community == nil {
		httpserver.WriteSuccess(c, http.StatusOK, FeedbackListResponse{Items: []FeedbackItem{}})
		return
	}
	status := strings.ToUpper(strings.TrimSpace(c.Query("status")))
	if status != "" && !validFeedbackStatuses[FeedbackStatus(status)] {
		invalidQuery(c, "status must be NEW, RESOLVED, or ARCHIVED.")
		return
	}
	resp, err := h.community.ListFeedback(c.Request.Context(), status)
	if err != nil {
		h.fail(c, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, resp)
}

// adminUpdateFeedbackStatus serves POST /api/v1/admin/publication/feedback/:id/status.
func (h *Handler) adminUpdateFeedbackStatus(c *gin.Context) {
	if h.community == nil {
		httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable, "Feedback service unavailable.", nil)
		return
	}
	var req feedbackStatusRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		invalidQuery(c, "status is required.")
		return
	}
	actor := "admin"
	if principal := auth.PrincipalFrom(c); principal != nil && principal.Email != "" {
		actor = principal.Email
	}
	updated, err := h.community.UpdateFeedbackStatus(c.Request.Context(), c.Param("id"), FeedbackStatus(strings.ToUpper(strings.TrimSpace(req.Status))), actor)
	if err != nil {
		h.fail(c, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, updated)
}

// adminTraffic serves GET /api/v1/admin/publication/traffic.
func (h *Handler) adminTraffic(c *gin.Context) {
	if h.community == nil {
		httpserver.WriteSuccess(c, http.StatusOK, AdminTrafficReport{Daily: []DailyTrafficRow{}, Monthly: []MonthlyTrafficRow{}})
		return
	}
	report, err := h.community.AdminTraffic(c.Request.Context())
	if err != nil {
		h.fail(c, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, report)
}
