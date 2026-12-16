package publication

import (
	"context"
	"errors"
	"github.com/giakiet05/thesis/apps/server/internal/apicache"
	"log/slog"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/auth"
	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/gin-gonic/gin"
)

// API is what the handlers need from Service; tests replace it with a fake.
type API interface {
	HotRanking(ctx context.Context, source, domain string) (PublicRanking, error)
	Topic(ctx context.Context, shortID string) (PublicTopic, error)
	Archive(ctx context.Context, filter ArchiveFilter, page int) (PublicPage, error)
	Day(ctx context.Context, day time.Time, page int) (PublicPage, error)
	Sitemap(ctx context.Context) ([]PublicSitemapEntry, error)
	TodayStats(ctx context.Context) (PublicSourceStats, error)
	AdminTopics(ctx context.Context, view AdminView) ([]AdminTopicRow, error)
	AdminTopic(ctx context.Context, topicID string) (AdminTopicRow, error)
	Summary(ctx context.Context) (AdminSummary, error)
	Rules(ctx context.Context) (Rules, error)
	SaveRules(ctx context.Context, rules Rules) (Rules, error)
	Apply(ctx context.Context, topicID string, action Action, actor, reason string) (AdminTopicRow, error)
}

// Handler serves the admin publication routes and the public read-only API.
type Handler struct {
	api       API
	logger    *slog.Logger
	devMode   bool
	community *CommunityService
}

// SetDevMode enables dev-only backtest namespace selection on the public API (ADR-0020).
func (h *Handler) SetDevMode(enabled bool) {
	h.devMode = enabled
}

// NewHandler builds the handler.
//
// @returns an error when api or logger is nil.
func NewHandler(api API, logger *slog.Logger) (*Handler, error) {
	if api == nil || logger == nil {
		return nil, errors.New("publication handler needs an API and a logger")
	}
	return &Handler{api: api, logger: logger}, nil
}

// RegisterAdminRoutes attaches the admin routes; the caller's group already enforces auth (reads: viewer, writes: admin).
func (h *Handler) RegisterAdminRoutes(group *gin.RouterGroup) {
	group.Use(h.namespaceMiddleware)
	group.GET("/topics", h.adminTopics)
	group.GET("/topics/:id", h.adminTopic)
	group.GET("/export/topics", h.adminExportTopics)
	group.GET("/summary", h.summary)
	group.GET("/rules", h.rules)
	group.PUT("/rules", h.saveRules)
	group.GET("/feedback", h.adminListFeedback)
	group.POST("/feedback/:id/status", h.adminUpdateFeedbackStatus)
	group.GET("/traffic", h.adminTraffic)
	for _, action := range []Action{ActionApprove, ActionHide, ActionRestore, ActionPin, ActionUnpin} {
		group.POST("/topics/:id/"+string(action), h.apply(action))
	}
}

// RegisterPublicRoutes attaches the public GET routes; they need no sign-in and return only allowlisted DTOs.
func (h *Handler) RegisterPublicRoutes(group *gin.RouterGroup) {
	group.Use(publicCache, h.namespaceMiddleware)
	group.GET("/rankings/hot", h.hotRanking)
	group.GET("/rankings/hot/export", h.publicExportRanking)
	group.GET("/rankings/rising", h.risingRanking)
	group.GET("/topics/:shortId", h.topic)
	group.GET("/topics/:shortId/export", h.publicExportTopic)
	group.GET("/archive", h.archive)
	group.GET("/archive/export", h.publicExportArchive)
	group.GET("/days/:date", h.day)
	group.GET("/sitemap", h.sitemap)
	group.GET("/stats/today", h.todayStats)
	group.GET("/namespaces", h.namespaces)
	group.GET("/traffic", h.trafficStats)
	group.POST("/traffic/ping", h.trafficPing)
	group.POST("/feedback", h.submitFeedback)
}

var namespacePattern = regexp.MustCompile(`^[a-zA-Z0-9._-]{1,64}$`)

// namespaceMiddleware attaches an optional `?namespace=` filter in dev mode only; production ignores it.
func (h *Handler) namespaceMiddleware(c *gin.Context) {
	if h.devMode {
		if ns := c.Query("namespace"); ns != "" {
			if !namespacePattern.MatchString(ns) {
				invalidQuery(c, "namespace must contain only letters, digits, dots, hyphens or underscores.")
				c.Abort()
				return
			}
			c.Header("Cache-Control", "no-store")
			c.Request = c.Request.WithContext(WithNamespace(c.Request.Context(), ns))
		}
	}
	c.Next()
}

// namespaces lists available backtest namespaces in dev mode; returns 404 in production.
func (h *Handler) namespaces(c *gin.Context) {
	if !h.devMode {
		httpserver.WriteError(c, http.StatusNotFound, httpserver.ErrorCode("NOT_FOUND"), "Not found.", nil)
		return
	}
	c.Header("Cache-Control", "no-store")
	type nsAPI interface {
		Namespaces(ctx context.Context) ([]string, error)
	}
	reader, ok := h.api.(nsAPI)
	if !ok {
		httpserver.WriteSuccess(c, http.StatusOK, map[string]any{"namespaces": []string{}})
		return
	}
	list, err := reader.Namespaces(c.Request.Context())
	if err != nil {
		h.fail(c, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, map[string]any{"namespaces": list})
}

// publicCache lets proxies and the web app keep public responses for a minute.
func publicCache(c *gin.Context) {
	c.Header("Cache-Control", "public, max-age=60")
	c.Next()
}

// fail maps service errors to the shared error envelope and logs unexpected ones.
func (h *Handler) fail(c *gin.Context, err error) {
	switch {
	case errors.Is(err, ErrTopicNotFound):
		httpserver.WriteError(c, http.StatusNotFound, httpserver.ErrorCodeTopicNotFound, "Topic was not found.", nil)
	case errors.Is(err, ErrPinLimit):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodeAnalyticsActionConflict, "At most 3 topics can be pinned.", nil)
	case errors.Is(err, ErrInvalidAction), errors.Is(err, ErrInvalidRules):
		httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeValidationFailed, err.Error(), nil)
	case errors.Is(err, ErrDatabaseUnavailable):
		h.logger.ErrorContext(c.Request.Context(), "publication storage failed", "request_id", httpserver.RequestIDFromContext(c), "error", err)
		httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable, "The database is temporarily unavailable.", nil)
	default:
		h.logger.ErrorContext(c.Request.Context(), "publication request failed", "request_id", httpserver.RequestIDFromContext(c), "error", err)
		httpserver.WriteError(c, http.StatusInternalServerError, httpserver.ErrorCodeInternalServerError, "The server could not complete the request.", nil)
	}
}

// invalidQuery answers 400 for a bad query or path parameter.
func invalidQuery(c *gin.Context, message string) {
	httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeInvalidQueryParameter, message, nil)
}

// codePattern accepts source keys and domain codes.
var codePattern = regexp.MustCompile(`^[a-z_A-Z]{1,32}$`)

// hotRanking serves GET /rankings/hot?source=&domain=.
func (h *Handler) hotRanking(c *gin.Context) {
	source, domain := c.Query("source"), c.Query("domain")
	if (source != "" && !codePattern.MatchString(source)) || (domain != "" && !codePattern.MatchString(domain)) {
		invalidQuery(c, "source and domain must be plain codes.")
		return
	}
	ranking, err := h.api.HotRanking(c.Request.Context(), source, domain)
	if err != nil {
		h.fail(c, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, ranking)
}

// risingRanking is reserved for plan v0.9.1 section 3.12; until its metric exists the ranking does not exist.
func (h *Handler) risingRanking(c *gin.Context) {
	httpserver.WriteError(c, http.StatusNotFound, httpserver.ErrorCodeTopicNotFound, "The rising ranking is not available yet.", nil)
}

// topic serves GET /topics/:shortId.
func (h *Handler) topic(c *gin.Context) {
	page, err := h.api.Topic(c.Request.Context(), c.Param("shortId"))
	if err != nil {
		h.fail(c, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, page)
}

// pageNumber parses ?page=, defaulting to 1.
func pageNumber(c *gin.Context) (int, bool) {
	raw := c.DefaultQuery("page", "1")
	page, err := strconv.Atoi(raw)
	return page, err == nil && page >= 1 && page <= 10_000
}

// monthPattern accepts YYYY-MM.
var monthPattern = regexp.MustCompile(`^\d{4}-(0[1-9]|1[0-2])$`)

var (
	validArchiveStatuses   = map[string]bool{"": true, "ACTIVE": true, "CANDIDATE": true, "RISING": true, "STABLE": true, "PEAKED": true, "FALLING": true, "ENDED": true}
	validArchiveSentiments = map[string]bool{"": true, "POSITIVE": true, "NEUTRAL": true, "NEGATIVE": true}
	validArchiveRisks      = map[string]bool{"": true, "LOW": true, "MEDIUM": true, "HIGH": true}
	validArchiveSorts      = map[string]bool{"": true, "featured": true, "recent": true, "score": true, "interactions": true, "items": true}
)

// archive serves GET /archive?month=YYYY-MM&q=&domain=&status=&sentiment=&risk=&sort=&page=.
func (h *Handler) archive(c *gin.Context) {
	month := c.Query("month")
	page, ok := pageNumber(c)
	if (month != "" && !monthPattern.MatchString(month)) || !ok {
		invalidQuery(c, "month must be YYYY-MM and page a positive number.")
		return
	}
	domain := c.Query("domain")
	status := c.Query("status")
	sentiment := c.Query("sentiment")
	risk := c.Query("risk")
	sortBy := c.Query("sort")
	query := strings.TrimSpace(c.Query("q"))
	if len([]rune(query)) > 100 {
		invalidQuery(c, "q must be at most 100 characters.")
		return
	}
	if (domain != "" && !codePattern.MatchString(domain)) || !validArchiveStatuses[status] ||
		!validArchiveSentiments[sentiment] || !validArchiveRisks[risk] || !validArchiveSorts[sortBy] {
		invalidQuery(c, "invalid archive filter parameter.")
		return
	}
	filter := ArchiveFilter{
		Month:     month,
		Query:     query,
		Domain:    domain,
		Status:    status,
		Sentiment: sentiment,
		Risk:      risk,
		Sort:      sortBy,
	}
	result, err := h.api.Archive(c.Request.Context(), filter, page)
	if err != nil {
		h.fail(c, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, result)
}

// day serves GET /days/:date with date YYYY-MM-DD (Vietnam calendar day).
func (h *Handler) day(c *gin.Context) {
	day, err := time.ParseInLocation(time.DateOnly, c.Param("date"), vietnam)
	page, ok := pageNumber(c)
	if err != nil || !ok {
		invalidQuery(c, "date must be YYYY-MM-DD and page a positive number.")
		return
	}
	result, err := h.api.Day(c.Request.Context(), day, page)
	if err != nil {
		h.fail(c, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, result)
}

// sitemap serves GET /sitemap.
func (h *Handler) sitemap(c *gin.Context) {
	entries, err := h.api.Sitemap(c.Request.Context())
	if err != nil {
		h.fail(c, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, entries)
}

// todayStats serves GET /stats/today.
func (h *Handler) todayStats(c *gin.Context) {
	stats, err := h.api.TodayStats(c.Request.Context())
	if err != nil {
		h.fail(c, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, stats)
}

// adminTopics serves GET /topics?view=pending|live|hidden.
func (h *Handler) adminTopics(c *gin.Context) {
	rows, err := h.api.AdminTopics(c.Request.Context(), AdminView(c.DefaultQuery("view", string(ViewPending))))
	if err != nil {
		h.fail(c, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, rows)
}

// adminTopic serves GET /topics/:id.
func (h *Handler) adminTopic(c *gin.Context) {
	row, err := h.api.AdminTopic(c.Request.Context(), c.Param("id"))
	if err != nil {
		h.fail(c, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, row)
}

// summary serves GET /summary.
func (h *Handler) summary(c *gin.Context) {
	summary, err := h.api.Summary(c.Request.Context())
	if err != nil {
		h.fail(c, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, summary)
}

// rules serves GET /rules.
func (h *Handler) rules(c *gin.Context) {
	rules, err := h.api.Rules(c.Request.Context())
	if err != nil {
		h.fail(c, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, rules)
}

// saveRules serves PUT /rules.
func (h *Handler) saveRules(c *gin.Context) {
	var body Rules
	if err := c.ShouldBindJSON(&body); err != nil {
		httpserver.WriteJSONDecodeError(c, err)
		return
	}
	saved, err := h.api.SaveRules(c.Request.Context(), body)
	if err != nil {
		h.fail(c, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, saved)
}

// actionBody is the optional JSON body of an admin action.
type actionBody struct {
	Reason string `json:"reason"`
}

// apply serves POST /topics/:id/<action>.
func (h *Handler) apply(action Action) gin.HandlerFunc {
	return func(c *gin.Context) {
		var body actionBody
		if c.Request.ContentLength > 0 {
			if err := c.ShouldBindJSON(&body); err != nil {
				httpserver.WriteJSONDecodeError(c, err)
				return
			}
		}
		actor := ""
		if principal := auth.PrincipalFrom(c); principal != nil {
			actor = principal.Email
		}
		row, err := h.api.Apply(c.Request.Context(), c.Param("id"), action, actor, body.Reason)
		if err != nil {
			h.fail(c, err)
			return
		}
		httpserver.WriteSuccess(c, http.StatusOK, row)
	}
}

// ConfigureCache attaches the shared cache to the concrete service at application composition time.
func (h *Handler) ConfigureCache(cache *apicache.Manager) {
	if service, ok := h.api.(*Service); ok {
		service.SetAPICache(cache)
	}
}
