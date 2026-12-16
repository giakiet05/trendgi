package analytics

import (
	"context"
	"encoding/csv"
	"encoding/json"
	"errors"
	"github.com/giakiet05/thesis/apps/server/internal/apicache"
	"github.com/giakiet05/thesis/apps/server/internal/events"
	"io"
	"log/slog"
	"net/http"
	"strings"
	"unicode/utf8"

	"github.com/giakiet05/thesis/apps/server/internal/auth"
	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/mongo"
)

// Store reads the analytics snapshot and persists human topic and trend actions with their history.
type Store interface {
	Snapshot(context.Context, string) (Snapshot, error)
	SetTopicCategory(context.Context, string, *TopicCategory) (*TopicCategoryOverride, error)
	SetTopicDomain(context.Context, string, *TopicDomain) (*TopicDomainOverride, error)
	HideTopic(context.Context, string, HideReason, string) (*TopicHidden, error)
	UnhideTopic(context.Context, string) error
	DismissTrend(context.Context, string, DismissReason, string) (TrendDismissalUpdate, error)
	RestoreTrend(context.Context, string) (TrendDismissalUpdate, error)
	SetTrendLabel(context.Context, string, *TrendLabelValue, string) (*TrendLabel, error)
	ListActions(context.Context, string) ([]ManualAction, error)
	ListTopicAnalyses(context.Context, string) ([]TopicAnalysisRecord, error)
	ListTrendAnalyses(context.Context, string) ([]TrendAnalysisRecord, error)
	TrendLabels(context.Context) ([]TrendLabelRow, error)
	Rename(context.Context, ActionSubject, string, *string) (NameUpdate, error)
	RequestReanalysis(context.Context, ActionSubject, string) (ReanalysisUpdate, error)
}

// Handler serves `/api/v1/admin/analytics`.
type Handler struct {
	reads           QueryReader
	store           Store
	logger          *slog.Logger
	devMode         bool
	backtestEnabled bool
}

// NewHandler rejects missing dependencies without I/O.
func NewHandler(store Store, logger *slog.Logger) (*Handler, error) {
	if store == nil || logger == nil {
		return nil, errors.New("analytics store and logger are required")
	}
	return &Handler{store: store, logger: logger}, nil
}

// SetBacktestEnabled allows signed-in dashboard users to read backtest namespaces independently of dev mode.
func (h *Handler) SetBacktestEnabled(enabled bool) {
	if h != nil {
		h.backtestEnabled = enabled
	}
}

// canReadNamespace reports whether the current request may read a non-live backtest namespace.
// Dev mode always allows it; outside dev mode, backtests must be enabled AND the caller must be signed in
// so public/anonymous requests on production never read backtest data.
func (h *Handler) canReadNamespace(c *gin.Context) bool {
	if h.devMode {
		return true
	}
	return h.backtestEnabled && auth.PrincipalFrom(c) != nil
}

// NewModule wires the repository and handler for a database.
//
// Parameters:
//   - devMode: whether the system mode is dev; only then may clients read a backtest series' namespace (ADR-0020).
func NewModule(database *mongo.Database, logger *slog.Logger, devMode bool) (*Handler, error) {
	repository, err := NewRepository(database)
	if err != nil {
		return nil, err
	}
	handler, err := NewHandler(repository, logger)
	if err != nil {
		return nil, err
	}
	handler.devMode = devMode
	handler.ConfigureCache(nil, nil)
	return handler, nil
}

// RegisterRoutes attaches analytics endpoints to the supplied group.
func (h *Handler) RegisterRoutes(group *gin.RouterGroup) error {
	if h == nil || group == nil {
		return errors.New("analytics handler is not initialized")
	}
	group.GET("/snapshot", h.Snapshot)
	group.GET("/insights", h.Insights)
	group.GET("/topics", h.List("topics"))
	group.GET("/topics/export", h.ExportList("topics"))
	group.GET("/trends", h.List("trends"))
	group.GET("/trends/export", h.ExportList("trends"))
	group.GET("/items", h.ListItems)
	group.GET("/topics/:id", h.Detail("topics"))
	group.GET("/trends/:id", h.Detail("trends"))
	group.GET("/items/:id", h.ItemDetail)
	group.PATCH("/topics/:id/category", h.UpdateTopicCategory)
	group.PATCH("/topics/:id/domain", h.UpdateTopicDomain)
	group.POST("/topics/:id/hide", h.HideTopic)
	group.POST("/topics/:id/unhide", h.UnhideTopic)
	group.POST("/trends/:id/dismiss", h.DismissTrend)
	group.POST("/trends/:id/restore", h.RestoreTrend)
	group.PUT("/trends/:id/label", h.LabelTrend)
	group.PUT("/topics/:id/name", h.rename(ActionSubjectTopic))
	group.PUT("/trends/:id/title", h.rename(ActionSubjectTrend))
	group.POST("/topics/:id/reanalyze", h.reanalyze(ActionSubjectTopic))
	group.POST("/trends/:id/reanalyze", h.reanalyze(ActionSubjectTrend))
	group.GET("/actions", h.ListActions)
	group.GET("/topics/:id/analyses", h.ListTopicAnalyses)
	group.GET("/trends/:id/analyses", h.ListTrendAnalyses)
	group.GET("/trend-labels.csv", h.TrendLabelsCSV)
	return nil
}

// Snapshot returns topics, trends and evidence items in the dashboard's contract shape.
//
// `?namespace=<series>` reads a backtest series instead of live data; it is only allowed in dev mode.
func (h *Handler) Snapshot(c *gin.Context) {
	namespace := strings.TrimSpace(c.Query("namespace"))
	if namespace != "" && !h.canReadNamespace(c) {
		httpserver.WriteError(c, http.StatusForbidden, httpserver.ErrorCodeDevModeRequired, "Backtest series can only be viewed when backtests are enabled for signed-in users.", nil)
		return
	}
	snapshot, err := h.store.Snapshot(c.Request.Context(), namespace)
	switch {
	case err == nil:
		httpserver.WriteSuccess(c, http.StatusOK, snapshot)
	case errors.Is(err, ErrDatabaseUnavailable):
		httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable, "The database is temporarily unavailable.", nil)
	default:
		h.logger.ErrorContext(c.Request.Context(), "read analytics snapshot failed", "request_id", httpserver.RequestIDFromContext(c), "error", err)
		httpserver.WriteError(c, http.StatusInternalServerError, httpserver.ErrorCodeInternalServerError, "The server could not complete the request.", nil)
	}
}

type updateTopicCategoryRequest struct {
	Category *string `json:"category"`
}

// UpdateTopicCategory persists or clears a human category override (EVENT, GENERAL, NOISE, or null) for one topic.
func (h *Handler) UpdateTopicCategory(c *gin.Context) {
	topicID := strings.TrimSpace(c.Param("id"))
	if topicID == "" {
		httpserver.WriteError(c, http.StatusUnprocessableEntity, httpserver.ErrorCodeValidationFailed, "Topic id is required.", []httpserver.ErrorDetail{{Field: "id", Message: "must not be empty"}})
		return
	}
	var payload updateTopicCategoryRequest
	decoder := json.NewDecoder(c.Request.Body)
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&payload); err != nil {
		httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeMalformedRequest, "Request body must be valid JSON with a category field.", nil)
		return
	}
	if err := decoder.Decode(&struct{}{}); err != io.EOF {
		httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeMalformedRequest, "Request body must contain a single JSON object.", nil)
		return
	}
	var category *TopicCategory
	if payload.Category != nil {
		value := TopicCategory(strings.ToUpper(strings.TrimSpace(*payload.Category)))
		if !value.IsValid() {
			httpserver.WriteError(c, http.StatusUnprocessableEntity, httpserver.ErrorCodeValidationFailed, "Category must be EVENT, GENERAL, NOISE, or null.", []httpserver.ErrorDetail{{Field: "category", Message: "must be EVENT, GENERAL, NOISE, or null"}})
			return
		}
		category = &value
	}
	override, err := h.store.SetTopicCategory(c.Request.Context(), topicID, category)
	switch {
	case err == nil:
		httpserver.WriteSuccess(c, http.StatusOK, TopicCategoryUpdate{TopicID: topicID, CategoryOverride: override})
	case errors.Is(err, ErrTopicNotFound):
		httpserver.WriteError(c, http.StatusNotFound, httpserver.ErrorCodeTopicNotFound, "Topic was not found.", nil)
	case errors.Is(err, ErrInvalidTopicCategory):
		httpserver.WriteError(c, http.StatusUnprocessableEntity, httpserver.ErrorCodeValidationFailed, "Category must be EVENT, GENERAL, NOISE, or null.", []httpserver.ErrorDetail{{Field: "category", Message: "must be EVENT, GENERAL, NOISE, or null"}})
	case errors.Is(err, ErrDatabaseUnavailable):
		httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable, "The database is temporarily unavailable.", nil)
	default:
		h.logger.ErrorContext(c.Request.Context(), "update topic category failed", "request_id", httpserver.RequestIDFromContext(c), "topic_id", topicID, "error", err)
		httpserver.WriteError(c, http.StatusInternalServerError, httpserver.ErrorCodeInternalServerError, "The server could not complete the request.", nil)
	}
}

type updateTopicDomainRequest struct {
	Domain *string `json:"domain"`
}

// domainMessage is the validation message of an unknown domain code.
const domainMessage = "must be NEWS, DRAMA, ECONOMY, TECH, ENTERTAINMENT, SPORTS, LIFESTYLE, OTHER, or null"

// UpdateTopicDomain persists or clears a human domain override (one of the eight domain codes, or null) for one
// topic (plan v0.9.1 3.13, ADR-0047). It never changes the topic's category, membership or trends.
func (h *Handler) UpdateTopicDomain(c *gin.Context) {
	topicID := strings.TrimSpace(c.Param("id"))
	if topicID == "" {
		httpserver.WriteError(c, http.StatusUnprocessableEntity, httpserver.ErrorCodeValidationFailed, "Topic id is required.", []httpserver.ErrorDetail{{Field: "id", Message: "must not be empty"}})
		return
	}
	var payload updateTopicDomainRequest
	decoder := json.NewDecoder(c.Request.Body)
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&payload); err != nil {
		httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeMalformedRequest, "Request body must be valid JSON with a domain field.", nil)
		return
	}
	if err := decoder.Decode(&struct{}{}); err != io.EOF {
		httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeMalformedRequest, "Request body must contain a single JSON object.", nil)
		return
	}
	invalid := func() {
		httpserver.WriteError(c, http.StatusUnprocessableEntity, httpserver.ErrorCodeValidationFailed, "Domain "+domainMessage+".", []httpserver.ErrorDetail{{Field: "domain", Message: domainMessage}})
	}
	var domain *TopicDomain
	if payload.Domain != nil {
		value := TopicDomain(strings.ToUpper(strings.TrimSpace(*payload.Domain)))
		if !value.IsValid() {
			invalid()
			return
		}
		domain = &value
	}
	override, err := h.store.SetTopicDomain(c.Request.Context(), topicID, domain)
	switch {
	case err == nil:
		httpserver.WriteSuccess(c, http.StatusOK, TopicDomainUpdate{TopicID: topicID, DomainOverride: override})
	case errors.Is(err, ErrTopicNotFound):
		httpserver.WriteError(c, http.StatusNotFound, httpserver.ErrorCodeTopicNotFound, "Topic was not found.", nil)
	case errors.Is(err, ErrInvalidTopicDomain):
		invalid()
	case errors.Is(err, ErrDatabaseUnavailable):
		httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable, "The database is temporarily unavailable.", nil)
	default:
		h.logger.ErrorContext(c.Request.Context(), "update topic domain failed", "request_id", httpserver.RequestIDFromContext(c), "topic_id", topicID, "error", err)
		httpserver.WriteError(c, http.StatusInternalServerError, httpserver.ErrorCodeInternalServerError, "The server could not complete the request.", nil)
	}
}

// reasonRequest is the closed body of `POST /topics/:id/hide` and `POST /trends/:id/dismiss`.
type reasonRequest struct {
	Reason *string `json:"reason"`
	Note   *string `json:"note"`
}

// labelRequest is the closed body of `PUT /trends/:id/label`; a null value clears the label.
type labelRequest struct {
	Value *string `json:"value"`
	Note  *string `json:"note"`
}

// HideTopic hides a topic with a reason (SPAM, DUPLICATE, OUT_OF_SCOPE, OTHER) and an optional note.
func (h *Handler) HideTopic(c *gin.Context) {
	topicID, ok := pathID(c)
	if !ok {
		return
	}
	var payload reasonRequest
	if !decodeClosedJSON(c, &payload) {
		return
	}
	reason := HideReason(normalizedEnum(payload.Reason))
	if !reason.IsValid() {
		writeInvalid(c, "reason", "must be SPAM, DUPLICATE, OUT_OF_SCOPE, or OTHER")
		return
	}
	note, ok := validatedNote(c, payload.Note)
	if !ok {
		return
	}
	hidden, err := h.store.HideTopic(c.Request.Context(), topicID, reason, note)
	if err != nil {
		h.writeActionError(c, err, "hide topic", topicID)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, TopicHiddenUpdate{TopicID: topicID, Hidden: hidden})
}

// UnhideTopic reverses a hide; 409 when the topic is not hidden. Any request body is ignored.
func (h *Handler) UnhideTopic(c *gin.Context) {
	topicID, ok := pathID(c)
	if !ok {
		return
	}
	if err := h.store.UnhideTopic(c.Request.Context(), topicID); err != nil {
		h.writeActionError(c, err, "unhide topic", topicID)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, TopicHiddenUpdate{TopicID: topicID})
}

// DismissTrend dismisses a trend with a reason (FALSE_ALARM, NOT_AN_EVENT, DUPLICATE, OTHER) and an optional note;
// 409 when the trend is ENDED, ARCHIVED or already DISMISSED.
func (h *Handler) DismissTrend(c *gin.Context) {
	trendID, ok := pathID(c)
	if !ok {
		return
	}
	var payload reasonRequest
	if !decodeClosedJSON(c, &payload) {
		return
	}
	reason := DismissReason(normalizedEnum(payload.Reason))
	if !reason.IsValid() {
		writeInvalid(c, "reason", "must be FALSE_ALARM, NOT_AN_EVENT, DUPLICATE, or OTHER")
		return
	}
	note, ok := validatedNote(c, payload.Note)
	if !ok {
		return
	}
	update, err := h.store.DismissTrend(c.Request.Context(), trendID, reason, note)
	if err != nil {
		h.writeActionError(c, err, "dismiss trend", trendID)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, update)
}

// RestoreTrend reverses a user dismissal; 409 unless the user dismissed the trend. Any request body is ignored.
func (h *Handler) RestoreTrend(c *gin.Context) {
	trendID, ok := pathID(c)
	if !ok {
		return
	}
	update, err := h.store.RestoreTrend(c.Request.Context(), trendID)
	if err != nil {
		h.writeActionError(c, err, "restore trend", trendID)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, update)
}

// LabelTrend sets a trend's evaluation label (CONFIRMED, FALSE_ALARM) or clears it with null.
func (h *Handler) LabelTrend(c *gin.Context) {
	trendID, ok := pathID(c)
	if !ok {
		return
	}
	var payload labelRequest
	if !decodeClosedJSON(c, &payload) {
		return
	}
	var value *TrendLabelValue
	if payload.Value != nil {
		label := TrendLabelValue(normalizedEnum(payload.Value))
		if !label.IsValid() {
			writeInvalid(c, "value", "must be CONFIRMED, FALSE_ALARM, or null")
			return
		}
		value = &label
	}
	note, ok := validatedNote(c, payload.Note)
	if !ok {
		return
	}
	label, err := h.store.SetTrendLabel(c.Request.Context(), trendID, value, note)
	if err != nil {
		h.writeActionError(c, err, "label trend", trendID)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, TrendLabelUpdate{TrendID: trendID, Label: label})
}

// ListActions returns the newest 50 manual actions, optionally for one `subject_id`.
func (h *Handler) ListActions(c *gin.Context) {
	subjectID := strings.TrimSpace(c.Query("subject_id"))
	actions, err := h.store.ListActions(c.Request.Context(), subjectID)
	if err != nil {
		h.writeActionError(c, err, "list manual actions", subjectID)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, actions)
}

// ListTopicAnalyses returns the LLM analysis history of one topic, oldest first (plan v0.7 T4).
func (h *Handler) ListTopicAnalyses(c *gin.Context) {
	topicID := strings.TrimSpace(c.Param("id"))
	analyses, err := h.store.ListTopicAnalyses(c.Request.Context(), topicID)
	if err != nil {
		h.writeActionError(c, err, "list topic analyses", topicID)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, analyses)
}

// ListTrendAnalyses returns the LLM analysis history of one trend, oldest first (plan v0.9 3.17).
func (h *Handler) ListTrendAnalyses(c *gin.Context) {
	trendID := strings.TrimSpace(c.Param("id"))
	analyses, err := h.store.ListTrendAnalyses(c.Request.Context(), trendID)
	if err != nil {
		h.writeActionError(c, err, "list trend analyses", trendID)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, analyses)
}

// trendLabelsHeader is the column order of `GET /trend-labels.csv`.
var trendLabelsHeader = []string{"trend_id", "topic_id", "title", "status", "label", "note", "labelled_at", "namespace"}

// TrendLabelsCSV exports one row per labelled trend as `text/csv` for offline evaluation.
func (h *Handler) TrendLabelsCSV(c *gin.Context) {
	rows, err := h.store.TrendLabels(c.Request.Context())
	if err != nil {
		h.writeActionError(c, err, "export trend labels", "")
		return
	}
	c.Header("Content-Type", "text/csv; charset=utf-8")
	c.Header("Content-Disposition", `attachment; filename="trend-labels.csv"`)
	c.Status(http.StatusOK)
	writer := csv.NewWriter(c.Writer)
	records := make([][]string, 0, len(rows)+1)
	records = append(records, trendLabelsHeader)
	for _, row := range rows {
		records = append(records, []string{row.TrendID, row.TopicID, row.Title, row.Status, string(row.Label), row.Note, row.LabelledAt, row.Namespace})
	}
	if err := writer.WriteAll(records); err != nil {
		// Headers are already sent, so the failure can only be logged.
		h.logger.ErrorContext(c.Request.Context(), "write trend labels csv failed", "request_id", httpserver.RequestIDFromContext(c), "error", err)
	}
}

// pathID reads the trimmed `:id` path parameter, writing a 422 when it is empty.
//
// @returns the ID and whether the handler may continue.
func pathID(c *gin.Context) (string, bool) {
	id := strings.TrimSpace(c.Param("id"))
	if id == "" {
		writeInvalid(c, "id", "must not be empty")
		return "", false
	}
	return id, true
}

// decodeClosedJSON decodes exactly one JSON object without unknown fields, writing a 400 otherwise.
//
// @returns whether the handler may continue.
func decodeClosedJSON(c *gin.Context, target any) bool {
	decoder := json.NewDecoder(c.Request.Body)
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(target); err != nil {
		httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeMalformedRequest, "Request body must be a valid JSON object with only the documented fields.", nil)
		return false
	}
	if err := decoder.Decode(&struct{}{}); err != io.EOF {
		httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeMalformedRequest, "Request body must contain a single JSON object.", nil)
		return false
	}
	return true
}

// normalizedEnum upper-cases and trims an optional enum value; nil becomes "".
func normalizedEnum(value *string) string {
	if value == nil {
		return ""
	}
	return strings.ToUpper(strings.TrimSpace(*value))
}

// validatedNote trims an optional note and writes a 422 when it exceeds MaxActionNoteRunes.
//
// @returns the note ("" when absent) and whether the handler may continue.
func validatedNote(c *gin.Context, note *string) (string, bool) {
	if note == nil {
		return "", true
	}
	value := strings.TrimSpace(*note)
	if utf8.RuneCountInString(value) > MaxActionNoteRunes {
		writeInvalid(c, "note", "must be at most 500 characters")
		return "", false
	}
	return value, true
}

// writeInvalid writes a 422 VALIDATION_FAILED for one field.
func writeInvalid(c *gin.Context, field, message string) {
	httpserver.WriteError(c, http.StatusUnprocessableEntity, httpserver.ErrorCodeValidationFailed, "Request contains an invalid "+field+".",
		[]httpserver.ErrorDetail{{Field: field, Message: message}})
}

// writeActionError maps manual action store errors to the public error envelope and logs unexpected ones.
//
// @param operation a short description for the log.
// @param subjectID the topic or trend ID for the log.
func (h *Handler) writeActionError(c *gin.Context, err error, operation, subjectID string) {
	switch {
	case errors.Is(err, ErrTopicNotFound):
		httpserver.WriteError(c, http.StatusNotFound, httpserver.ErrorCodeTopicNotFound, "Topic was not found.", nil)
	case errors.Is(err, ErrTrendNotFound):
		httpserver.WriteError(c, http.StatusNotFound, httpserver.ErrorCodeTrendNotFound, "Trend was not found.", nil)
	case errors.Is(err, ErrActionConflict):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodeAnalyticsActionConflict, "The action does not apply to the current state.", nil)
	case errors.Is(err, ErrInvalidActionValue):
		httpserver.WriteError(c, http.StatusUnprocessableEntity, httpserver.ErrorCodeValidationFailed, "Request contains an invalid value.", nil)
	case errors.Is(err, ErrDatabaseUnavailable):
		httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable, "The database is temporarily unavailable.", nil)
	default:
		h.logger.ErrorContext(c.Request.Context(), operation+" failed", "request_id", httpserver.RequestIDFromContext(c), "subject_id", subjectID, "error", err)
		httpserver.WriteError(c, http.StatusInternalServerError, httpserver.ErrorCodeInternalServerError, "The server could not complete the request.", nil)
	}
}

// ConfigureCache installs the service boundary without changing controller or repository responsibilities.
func (h *Handler) ConfigureCache(cache *apicache.Manager, publisher events.Publisher) {
	store := h.store
	if old, ok := store.(*Service); ok {
		store = old.Store
	}
	service := NewService(store, cache, publisher)
	h.store = service
	h.reads = service
}

// List validates a closed query and writes page metadata with counts for all matching category tabs.
func (h *Handler) List(collection string) gin.HandlerFunc {
	return func(c *gin.Context) {
		q, err := ParseListQuery(c.Request.URL.Query(), collection)
		if err != nil {
			httpserver.WriteError(c, 400, httpserver.ErrorCodeValidationFailed, err.Error(), nil)
			return
		}
		if q.Namespace != "" && !h.canReadNamespace(c) {
			httpserver.WriteError(c, 403, httpserver.ErrorCodeDevModeRequired, "Backtest series can only be viewed when backtests are enabled for signed-in users.", nil)
			return
		}
		if h.reads == nil {
			httpserver.WriteError(c, 503, httpserver.ErrorCodeDatabaseUnavailable, "Analytics reader is unavailable.", nil)
			return
		}
		result, err := h.reads.List(c.Request.Context(), collection, q)
		if err != nil {
			h.queryError(c, err)
			return
		}
		c.Header("Cache-Control", "no-store")
		c.JSON(200, gin.H{"success": true, "data": result.Items, "meta": gin.H{"page": result.Page, "counts": result.Counts, "request_id": httpserver.RequestIDFromContext(c)}})
	}
}

// Detail serves one namespace-scoped record; direct links do not depend on having loaded a list first.
func (h *Handler) Detail(collection string) gin.HandlerFunc {
	return func(c *gin.Context) {
		values := c.Request.URL.Query()
		if len(values) > 1 || len(values["namespace"]) > 1 || (len(values) == 1 && values.Get("namespace") == "") {
			httpserver.WriteError(c, 400, httpserver.ErrorCodeValidationFailed, "Only namespace is supported.", nil)
			return
		}
		namespace := strings.TrimSpace(c.Query("namespace"))
		if len(namespace) > 200 {
			httpserver.WriteError(c, 400, httpserver.ErrorCodeValidationFailed, "Namespace is too long.", nil)
			return
		}
		if namespace != "" && !h.canReadNamespace(c) {
			httpserver.WriteError(c, 403, httpserver.ErrorCodeDevModeRequired, "Backtest series can only be viewed when backtests are enabled for signed-in users.", nil)
			return
		}
		if h.reads == nil {
			httpserver.WriteError(c, 503, httpserver.ErrorCodeDatabaseUnavailable, "Analytics reader is unavailable.", nil)
			return
		}
		result, err := h.reads.Detail(c.Request.Context(), collection, c.Param("id"), namespace)
		if err != nil {
			h.queryError(c, err)
			return
		}
		c.Header("Cache-Control", "no-store")
		httpserver.WriteSuccess(c, 200, result)
	}
}

// ListItems serves GET /api/v1/admin/analytics/items with DB-side filtering and pagination.
//
// @param c Gin request context.
func (h *Handler) ListItems(c *gin.Context) {
	q, err := ParseItemListQuery(c.Request.URL.Query())
	if err != nil {
		httpserver.WriteError(c, 400, httpserver.ErrorCodeValidationFailed, err.Error(), nil)
		return
	}
	if q.Namespace != "" && !h.canReadNamespace(c) {
		httpserver.WriteError(c, 403, httpserver.ErrorCodeDevModeRequired, "Backtest series can only be viewed when backtests are enabled for signed-in users.", nil)
		return
	}
	if h.reads == nil {
		httpserver.WriteError(c, 503, httpserver.ErrorCodeDatabaseUnavailable, "Analytics reader is unavailable.", nil)
		return
	}
	result, err := h.reads.ListItems(c.Request.Context(), q)
	if err != nil {
		h.queryError(c, err)
		return
	}
	c.Header("Cache-Control", "no-store")
	c.JSON(200, gin.H{"success": true, "data": result.Items, "meta": gin.H{"page": result.Page, "topics": result.Topics, "request_id": httpserver.RequestIDFromContext(c)}})
}

// ItemDetail serves GET /api/v1/admin/analytics/items/:id for one content item and its metric history.
//
// @param c Gin request context.
func (h *Handler) ItemDetail(c *gin.Context) {
	values := c.Request.URL.Query()
	if len(values) > 1 || len(values["namespace"]) > 1 || (len(values) == 1 && values.Get("namespace") == "") {
		httpserver.WriteError(c, 400, httpserver.ErrorCodeValidationFailed, "Only namespace is supported.", nil)
		return
	}
	namespace := strings.TrimSpace(c.Query("namespace"))
	if len(namespace) > 200 {
		httpserver.WriteError(c, 400, httpserver.ErrorCodeValidationFailed, "Namespace is too long.", nil)
		return
	}
	if namespace != "" && !h.canReadNamespace(c) {
		httpserver.WriteError(c, 403, httpserver.ErrorCodeDevModeRequired, "Backtest series can only be viewed when backtests are enabled for signed-in users.", nil)
		return
	}
	if h.reads == nil {
		httpserver.WriteError(c, 503, httpserver.ErrorCodeDatabaseUnavailable, "Analytics reader is unavailable.", nil)
		return
	}
	result, err := h.reads.ItemDetail(c.Request.Context(), strings.TrimSpace(c.Param("id")), namespace)
	if err != nil {
		h.queryError(c, err)
		return
	}
	c.Header("Cache-Control", "no-store")
	httpserver.WriteSuccess(c, 200, result)
}

// queryError maps bounded analytics read failures without exposing database internals to clients.
func (h *Handler) queryError(c *gin.Context, err error) {
	if errors.Is(err, ErrTopicNotFound) {
		httpserver.WriteError(c, 404, httpserver.ErrorCodeTopicNotFound, "Record not found.", nil)
		return
	}
	h.logger.ErrorContext(c.Request.Context(), "analytics query failed", "request_id", httpserver.RequestIDFromContext(c), "error", err)
	httpserver.WriteError(c, 503, httpserver.ErrorCodeDatabaseUnavailable, "Analytics is temporarily unavailable.", nil)
}
