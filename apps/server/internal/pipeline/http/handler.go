package pipelinehttp

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"github.com/gin-gonic/gin"
	"github.com/google/uuid"
)

// Service declares the pipeline operations consumed by HTTP.
type Service interface {
	CreateRunWithOverrides(context.Context, string, model.Kind, *model.Criteria, *time.Time, map[string]any) (model.PipelineRun, bool, error)
	GetConfig(context.Context) (model.ProcessingConfig, error)
	UpdateConfig(context.Context, int64, map[string]any, string) (model.ProcessingConfig, error)
	ConfigHistory(context.Context) ([]model.ConfigRevision, error)
	GetSchedule(context.Context) (model.IngestScheduleView, error)
	UpdateSchedule(context.Context, int64, model.IngestSchedule) (model.IngestScheduleView, error)
	ResetAnalytics(context.Context, bool) (model.AnalyticsReset, error)
	ReclusterPreview(context.Context, *time.Time) (model.ReclusterPreview, error)
	Recluster(context.Context, string, *time.Time) (model.PipelineRun, bool, error)
	ListResets(context.Context) ([]model.AnalyticsReset, error)
	GetRun(context.Context, string) (model.PipelineRun, error)
	PinRun(context.Context, string, bool) (model.PipelineRun, error)
	ListRuns(context.Context, model.RunListOptions) (model.Page[model.PipelineRun], error)
	Control(context.Context, string, string, int64) (model.PipelineRun, error)
	Summary(context.Context) (model.RunSummary, error)
	ListDocuments(context.Context, model.DocumentListOptions) (model.Page[model.ItemDocument], error)
	GetDocument(context.Context, string) (model.DocumentDetail, error)
	GetClusterMap(context.Context, string) (model.ClusterMap, error)
	PreviewOffsetReset(context.Context, string, *time.Time) (model.OffsetReset, error)
	CreateOffsetReset(context.Context, string, *time.Time, string) (model.OffsetReset, error)
	ListOffsetResets(context.Context) ([]model.OffsetReset, error)
	CreateBacktest(context.Context, string, time.Time, time.Time, int64, map[string]any) (model.BacktestSeries, error)
	ListBacktests(context.Context) ([]model.BacktestSeries, error)
	GetBacktest(context.Context, string) (model.BacktestSeries, error)
	ControlBacktest(context.Context, string, string) (model.BacktestSeries, error)
}

// Handler serves `/api/v1/admin/pipeline`.
type Handler struct {
	service            Service
	logger             *slog.Logger
	devMode            bool
	backtestEnabled    bool
	runNotifier        func(context.Context, string) (any, error)
	memoryLimitMB      int64
	memoryThresholdPct int
}

// NewHandler rejects missing dependencies without performing I/O.
func NewHandler(service Service, logger *slog.Logger) (*Handler, error) {
	if service == nil || logger == nil {
		return nil, errors.New("pipeline service and logger are required")
	}
	return &Handler{
		service:            service,
		logger:             logger,
		memoryLimitMB:      model.DefaultProcessorMemoryLimitMB,
		memoryThresholdPct: model.DefaultMemoryAlertThresholdPercent,
	}, nil
}

// WithReportLimits configures the processor RAM ceiling and warning threshold used in run reports.
func (h *Handler) WithReportLimits(memoryLimitMB int64, thresholdPct int) *Handler {
	if memoryLimitMB > 0 {
		h.memoryLimitMB = memoryLimitMB
	}
	if thresholdPct > 0 && thresholdPct <= 100 {
		h.memoryThresholdPct = thresholdPct
	}
	return h
}

// WithRunNotifier attaches the manual Telegram/email resend callback for `POST /runs/:run_id/notify`.
func (h *Handler) WithRunNotifier(fn func(context.Context, string) (any, error)) *Handler {
	h.runNotifier = fn
	return h
}

func (h *Handler) runResponse(run model.PipelineRun) RunResponse {
	return NewRunResponseWithLimits(run, h.memoryLimitMB, h.memoryThresholdPct)
}

// WithDevMode enables the development-only endpoints (`/dev/*`, ADR-0020) and returns the handler.
// When enabled, backtest series are also enabled unless overridden by WithBacktestEnabled.
func (h *Handler) WithDevMode(devMode bool) *Handler {
	h.devMode = devMode
	if devMode {
		h.backtestEnabled = true
	}
	return h
}

// WithBacktestEnabled controls whether admin `/backtests` endpoints are enabled independently of dev mode.
func (h *Handler) WithBacktestEnabled(enabled bool) *Handler {
	h.backtestEnabled = enabled
	return h
}

// RegisterRoutes attaches the endpoints to the `/pipeline` group.
func RegisterRoutes(group *gin.RouterGroup, h *Handler) error {
	if group == nil || h == nil {
		return errors.New("pipeline route group and handler are required")
	}
	group.GET("/summary", h.Summary)
	group.GET("/runs", h.ListRuns)
	group.POST("/runs", h.CreateRun)
	group.GET("/runs/:run_id", h.GetRun)
	group.GET("/runs/:run_id/cluster-map", h.GetClusterMap)
	for _, action := range []string{model.ActionPause, model.ActionResume, model.ActionCancel, model.ActionRetry} {
		group.POST("/runs/:run_id/"+action, func(c *gin.Context) { h.control(c, action) })
	}
	group.POST("/runs/:run_id/pin", func(c *gin.Context) { h.pin(c, true) })
	group.POST("/runs/:run_id/unpin", func(c *gin.Context) { h.pin(c, false) })
	group.POST("/runs/:run_id/notify", h.NotifyRun)
	group.GET("/config", h.GetConfig)
	group.PUT("/config", h.UpdateConfig)
	group.GET("/config/history", h.ConfigHistory)
	group.GET("/schedule", h.GetSchedule)
	group.PUT("/schedule", h.UpdateSchedule)
	group.GET("/offset-resets", h.ListOffsetResets)
	group.POST("/offset-resets/preview", h.PreviewOffsetReset)
	group.POST("/offset-resets", h.CreateOffsetReset)
	backtests := group.Group("/backtests", httpserver.DevOnly(h.backtestEnabled))
	backtests.GET("", h.ListBacktests)
	backtests.POST("", h.CreateBacktest)
	backtests.GET("/:series_id", h.GetBacktest)
	for _, action := range []string{"pause", "resume", "cancel", "retry"} {
		backtests.POST("/:series_id/"+action, func(c *gin.Context) { h.controlBacktest(c, action) })
	}
	dev := group.Group("/dev", httpserver.DevOnly(h.devMode))
	dev.POST("/reset-analytics", h.ResetAnalytics)
	dev.GET("/resets", h.ListResets)
	dev.GET("/recluster", h.ReclusterPreview)
	dev.POST("/recluster", h.Recluster)
	group.GET("/documents", h.ListDocuments)
	group.GET("/documents/:document_id", h.GetDocument)
	return nil
}

// CreateRun accepts `{kind, criteria?, evaluated_at?}` with a UUIDv7 `Idempotency-Key`.
func (h *Handler) CreateRun(c *gin.Context) {
	keys := c.Request.Header.Values("Idempotency-Key")
	if len(keys) != 1 {
		h.writeError(c, "create pipeline run failed", model.ErrInvalidCommandID)
		return
	}
	var request CreateRunRequest
	if err := httpserver.DecodeJSONBody(c.Request, &request); err != nil {
		h.writeError(c, "decode pipeline run failed", err)
		return
	}
	kind, criteria, evaluatedAt, err := request.Domain()
	if err != nil {
		h.writeError(c, "invalid pipeline run", err)
		return
	}
	run, created, err := h.service.CreateRunWithOverrides(c.Request.Context(), keys[0], kind, criteria, evaluatedAt, request.Parameters)
	if err != nil {
		h.writeError(c, "create pipeline run failed", err)
		return
	}
	status := http.StatusOK
	if created {
		status = http.StatusAccepted
		c.Header("Location", "/api/v1/admin/pipeline/runs/"+run.ID)
	}
	httpserver.WriteSuccess(c, status, NewRunResponse(run))
}

// ResetAnalytics deletes analytics from `{include_backtests, confirm: "RESET"}` (dev mode only).
func (h *Handler) ResetAnalytics(c *gin.Context) {
	var input struct {
		IncludeBacktests bool   `json:"include_backtests"`
		Confirm          string `json:"confirm"`
	}
	if err := httpserver.DecodeJSONBody(c.Request, &input); err != nil {
		h.writeError(c, "decode analytics reset failed", err)
		return
	}
	if input.Confirm != "RESET" {
		h.writeError(c, "invalid analytics reset", model.NewValidationError("confirm", `must be "RESET"`))
		return
	}
	reset, err := h.service.ResetAnalytics(c.Request.Context(), input.IncludeBacktests)
	if err != nil {
		h.writeError(c, "analytics reset failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, reset)
}

// ListResets returns recent analytics resets, newest first (dev mode only).
func (h *Handler) ListResets(c *gin.Context) {
	resets, err := h.service.ListResets(c.Request.Context())
	if err != nil {
		h.writeError(c, "list analytics resets failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, resets)
}

// reclusterTime parses an optional RFC 3339 `evaluated_at`; empty means the newest document.
func reclusterTime(raw string) (*time.Time, error) {
	if raw == "" {
		return nil, nil
	}
	at, err := time.Parse(time.RFC3339, raw)
	if err != nil {
		return nil, model.NewValidationError("evaluated_at", "must be an RFC 3339 time")
	}
	return &at, nil
}

// ReclusterPreview reports the window and document counts of a re-cluster at `?evaluated_at=` (dev mode only).
func (h *Handler) ReclusterPreview(c *gin.Context) {
	at, err := reclusterTime(c.Query("evaluated_at"))
	if err != nil {
		h.writeError(c, "invalid re-cluster preview", err)
		return
	}
	preview, err := h.service.ReclusterPreview(c.Request.Context(), at)
	if err != nil {
		h.writeError(c, "re-cluster preview failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, preview)
}

// Recluster starts the EVALUATE run of `{evaluated_at?}` with an Idempotency-Key, like run creation (dev mode only).
func (h *Handler) Recluster(c *gin.Context) {
	keys := c.Request.Header.Values("Idempotency-Key")
	if len(keys) != 1 {
		h.writeError(c, "re-cluster failed", model.ErrInvalidCommandID)
		return
	}
	var input struct {
		EvaluatedAt string `json:"evaluated_at"`
	}
	if err := httpserver.DecodeJSONBody(c.Request, &input); err != nil {
		h.writeError(c, "decode re-cluster failed", err)
		return
	}
	at, err := reclusterTime(input.EvaluatedAt)
	if err != nil {
		h.writeError(c, "invalid re-cluster", err)
		return
	}
	run, created, err := h.service.Recluster(c.Request.Context(), keys[0], at)
	if err != nil {
		h.writeError(c, "re-cluster failed", err)
		return
	}
	status := http.StatusOK
	if created {
		status = http.StatusAccepted
		c.Header("Location", "/api/v1/admin/pipeline/runs/"+run.ID)
	}
	httpserver.WriteSuccess(c, status, NewRunResponse(run))
}

// control applies pause, resume, cancel or retry with `{expected_control_revision}`.
func (h *Handler) control(c *gin.Context, action string) {
	var input struct {
		Expected *int64 `json:"expected_control_revision"`
	}
	if err := httpserver.DecodeJSONBody(c.Request, &input); err != nil {
		h.writeError(c, "decode pipeline control failed", err)
		return
	}
	if input.Expected == nil || *input.Expected < 0 {
		h.writeError(c, "invalid pipeline control", model.NewValidationError("expected_control_revision", "is required and must be non-negative"))
		return
	}
	run, err := h.service.Control(c.Request.Context(), c.Param("run_id"), action, *input.Expected)
	if err != nil {
		h.writeError(c, "pipeline control failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusAccepted, NewRunResponse(run))
}

// pin keeps the documents, clusters and map of a run past the retention period, or releases them.
func (h *Handler) pin(c *gin.Context, pinned bool) {
	run, err := h.service.PinRun(c.Request.Context(), c.Param("run_id"), pinned)
	if err != nil {
		h.writeError(c, "pin pipeline run failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, h.runResponse(run))
}

// NotifyRun re-sends a pipeline run summary report through the configured notification channels.
func (h *Handler) NotifyRun(c *gin.Context) {
	if h.runNotifier == nil {
		httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable, "Notifications are not configured.", nil)
		return
	}
	runID := c.Param("run_id")
	if _, err := h.service.GetRun(c.Request.Context(), runID); err != nil {
		h.writeError(c, "get pipeline run failed", err)
		return
	}
	report, err := h.runNotifier(c.Request.Context(), runID)
	if err != nil {
		h.writeError(c, "send pipeline run report failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, report)
}

// GetRun returns one run, refreshed from the worker while active.
func (h *Handler) GetRun(c *gin.Context) {
	run, err := h.service.GetRun(c.Request.Context(), c.Param("run_id"))
	if err != nil {
		h.writeError(c, "get pipeline run failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, h.runResponse(run))
}

// ListRuns returns run history newest first.
func (h *Handler) ListRuns(c *gin.Context) {
	query, err := ParseRunQuery(c.Request.URL.RawQuery)
	if err != nil {
		writeQueryError(c, err)
		return
	}
	page, err := h.service.ListRuns(c.Request.Context(), query)
	if err != nil {
		h.writeError(c, "list pipeline runs failed", err)
		return
	}
	items := make([]RunResponse, 0, len(page.Items))
	for _, run := range page.Items {
		items = append(items, NewRunResponse(run))
	}
	httpserver.WritePage(c, http.StatusOK, items, pageMeta(query.PageNumber, query.PageSize, page.TotalItems))
}

// Summary returns data volumes and the latest and active runs.
func (h *Handler) Summary(c *gin.Context) {
	summary, err := h.service.Summary(c.Request.Context())
	if err != nil {
		h.writeError(c, "pipeline summary failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, NewSummaryResponse(summary))
}

// ListDocuments returns a paginated, filtered document list.
func (h *Handler) ListDocuments(c *gin.Context) {
	query, err := ParseDocumentQuery(c.Request.URL.RawQuery)
	if err != nil {
		writeQueryError(c, err)
		return
	}
	page, err := h.service.ListDocuments(c.Request.Context(), query)
	if err != nil {
		h.writeError(c, "list item documents failed", err)
		return
	}
	items := make([]DocumentResponse, 0, len(page.Items))
	for _, document := range page.Items {
		items = append(items, NewDocumentResponse(document))
	}
	httpserver.WritePage(c, http.StatusOK, items, pageMeta(query.PageNumber, query.PageSize, page.TotalItems))
}

// GetDocument returns one document with its item and observation history.
func (h *Handler) GetDocument(c *gin.Context) {
	detail, err := h.service.GetDocument(c.Request.Context(), c.Param("document_id"))
	if err != nil {
		h.writeError(c, "get item document failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, NewDocumentDetailResponse(detail))
}

// configResponse is the processing configuration with the editable fields and their current values.
type configResponse struct {
	model.ProcessingConfig
	Fields []model.ConfigField `json:"fields"`
	Values map[string]any      `json:"values"`
}

// GetConfig returns the current processing configuration, its editable fields and their values.
func (h *Handler) GetConfig(c *gin.Context) {
	config, err := h.service.GetConfig(c.Request.Context())
	if err != nil {
		h.writeError(c, "get processing config failed", err)
		return
	}
	h.writeConfig(c, config)
}

// UpdateConfig applies `{expected_revision, changes, note}` and returns the new configuration.
func (h *Handler) UpdateConfig(c *gin.Context) {
	var input struct {
		ExpectedRevision *int64         `json:"expected_revision"`
		Changes          map[string]any `json:"changes"`
		Note             string         `json:"note"`
	}
	if err := httpserver.DecodeJSONBody(c.Request, &input); err != nil {
		h.writeError(c, "decode processing config failed", err)
		return
	}
	if input.ExpectedRevision == nil || *input.ExpectedRevision < 1 {
		h.writeError(c, "invalid processing config", model.NewValidationError("expected_revision", "is required and must be positive"))
		return
	}
	config, err := h.service.UpdateConfig(c.Request.Context(), *input.ExpectedRevision, input.Changes, input.Note)
	if err != nil {
		h.writeError(c, "update processing config failed", err)
		return
	}
	h.writeConfig(c, config)
}

// GetSchedule returns the automatic INGEST schedule with its next due time.
func (h *Handler) GetSchedule(c *gin.Context) {
	view, err := h.service.GetSchedule(c.Request.Context())
	if err != nil {
		h.writeError(c, "get ingest schedule failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, view)
}

// UpdateSchedule replaces the schedule from `{expected_revision, enabled, anchor_time, interval_minutes, timezone}`.
func (h *Handler) UpdateSchedule(c *gin.Context) {
	var input struct {
		ExpectedRevision *int64 `json:"expected_revision"`
		Enabled          *bool  `json:"enabled"`
		AnchorTime       string `json:"anchor_time"`
		IntervalMinutes  int    `json:"interval_minutes"`
		Timezone         string `json:"timezone"`
	}
	if err := httpserver.DecodeJSONBody(c.Request, &input); err != nil {
		h.writeError(c, "decode ingest schedule failed", err)
		return
	}
	if input.ExpectedRevision == nil || *input.ExpectedRevision < 1 {
		h.writeError(c, "invalid ingest schedule", model.NewValidationError("expected_revision", "is required and must be positive"))
		return
	}
	if input.Enabled == nil {
		h.writeError(c, "invalid ingest schedule", model.NewValidationError("enabled", "is required"))
		return
	}
	view, err := h.service.UpdateSchedule(c.Request.Context(), *input.ExpectedRevision, model.IngestSchedule{
		Enabled: *input.Enabled, AnchorTime: input.AnchorTime, IntervalMinutes: input.IntervalMinutes, Timezone: input.Timezone})
	if err != nil {
		h.writeError(c, "update ingest schedule failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, view)
}

// ConfigHistory lists configuration revisions, newest first.
func (h *Handler) ConfigHistory(c *gin.Context) {
	history, err := h.service.ConfigHistory(c.Request.Context())
	if err != nil {
		h.writeError(c, "list processing config history failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, history)
}

// writeConfig renders a configuration with its fields and flat values.
func (h *Handler) writeConfig(c *gin.Context, config model.ProcessingConfig) {
	values, err := model.ConfigValues(config.Parameters)
	if err != nil {
		h.writeError(c, "render processing config failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, configResponse{ProcessingConfig: config, Fields: model.ConfigFields, Values: values})
}

// writeError maps domain errors to the public envelope and logs unexpected ones.
func (h *Handler) writeError(c *gin.Context, operation string, err error) {
	var unknownField *httpserver.UnknownJSONFieldError
	var typeError *httpserver.JSONTypeError
	var validation *model.ValidationError
	switch {
	case errors.As(err, &unknownField), errors.As(err, &typeError), errors.Is(err, httpserver.ErrMalformedJSON):
		httpserver.WriteJSONDecodeError(c, err)
	case errors.As(err, &validation):
		httpserver.WriteError(c, http.StatusUnprocessableEntity, httpserver.ErrorCodeValidationFailed, "The request contains invalid values.",
			[]httpserver.ErrorDetail{{Field: validation.Field, Message: validation.Message}})
	case errors.Is(err, model.ErrClusterMapNotFound):
		httpserver.WriteError(c, http.StatusNotFound, "CLUSTER_MAP_NOT_FOUND", "No cluster map is available for this run.", nil)
	case errors.Is(err, model.ErrInvalidID):
		httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeMalformedRequest, "The identifier must be a canonical UUID.", nil)
	case errors.Is(err, model.ErrInvalidCommandID):
		httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeMalformedRequest, "Exactly one Idempotency-Key with a canonical UUIDv7 is required.", nil)
	case errors.Is(err, model.ErrIdempotencyKeyReused):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodeIdempotencyKeyReused, "The idempotency key belongs to another command.", nil)
	case errors.Is(err, model.ErrRunAlreadyActive):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodePipelineRunAlreadyActive, "Another pipeline run is still active.", nil)
	case errors.Is(err, model.ErrControlConflict):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodePipelineControlConflict, "The run state or control revision has changed.", nil)
	case errors.Is(err, model.ErrRunDetailsExpired):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodePipelineRunDetailsExpired, "The documents and clusters of this run were already deleted.", nil)
	case errors.Is(err, model.ErrStepRetired):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodePipelineStepRetired, "The run stopped at a step that is no longer part of the pipeline and cannot be retried.", nil)
	case errors.Is(err, model.ErrScheduleRevisionConflict):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodeConfigRevisionConflict, "The ingest schedule changed since it was loaded.", nil)
	case errors.Is(err, model.ErrConfigRevisionConflict):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodeConfigRevisionConflict, "The processing configuration changed since it was loaded.", nil)
	case errors.Is(err, model.ErrProcessingNotConfigured):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodePipelineProcessingNotConfigured, "The Processing stage is not configured on the server.", nil)
	case errors.Is(err, model.ErrEvaluationOutOfOrder):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodePipelineEvaluationOutOfOrder, "The evaluation time is earlier than the last completed evaluation.", nil)
	case errors.Is(err, model.ErrIngestActive):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodePipelineIngestActive, "An ingest run is still active; reset the read point after it finishes.", nil)
	case errors.Is(err, model.ErrWorkerUnavailable):
		httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeProcessorUnavailable, "The Processor or Kafka could not be reached.", nil)
	case errors.Is(err, model.ErrBacktestNotFound):
		httpserver.WriteError(c, http.StatusNotFound, httpserver.ErrorCodeBacktestNotFound, "The backtest series was not found.", nil)
	case errors.Is(err, model.ErrBacktestNameTaken):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodeBacktestNameTaken, "A backtest series with this name already exists.", nil)
	case errors.Is(err, model.ErrBacktestControlConflict):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodeBacktestControlConflict, "The series status does not allow this action.", nil)
	case errors.Is(err, model.ErrRunNotFound):
		httpserver.WriteError(c, http.StatusNotFound, httpserver.ErrorCodePipelineRunNotFound, "The pipeline run was not found.", nil)
	case errors.Is(err, model.ErrDocumentNotFound):
		httpserver.WriteError(c, http.StatusNotFound, httpserver.ErrorCodeItemDocumentNotFound, "The item document was not found.", nil)
	case errors.Is(err, model.ErrDatabaseUnavailable):
		httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable, "The database is temporarily unavailable.", nil)
	default:
		h.logger.ErrorContext(c.Request.Context(), operation, "request_id", httpserver.RequestIDFromContext(c), "error", err)
		httpserver.WriteError(c, http.StatusInternalServerError, httpserver.ErrorCodeInternalServerError, "The server could not complete the request.", nil)
	}
}

// writeQueryError reports an invalid query field with the shared query error code.
func writeQueryError(c *gin.Context, err error) {
	field, message := "query", "contains invalid parameters"
	var validation *model.ValidationError
	if errors.As(err, &validation) {
		field, message = validation.Field, validation.Message
	}
	httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeInvalidQueryParameter,
		"The query parameters are invalid.", []httpserver.ErrorDetail{{Field: field, Message: message}})
}

// pageMeta computes page counts for the response envelope.
func pageMeta(number, size, total int64) httpserver.PageMeta {
	pages := total / size
	if total%size != 0 {
		pages++
	}
	return httpserver.PageMeta{Number: number, Size: size, TotalItems: total, TotalPages: pages}
}

// isCanonicalUUID accepts canonical lowercase RFC 4122 UUIDs (used by query filters).
func isCanonicalUUID(value string) bool {
	id, err := uuid.Parse(value)
	return err == nil && id.Variant() == uuid.RFC4122 && id.String() == value
}

// offsetResetRequest is the body of the offset reset endpoints: `{target, at?, reason?}`.
type offsetResetRequest struct {
	Target string     `json:"target"`
	At     *time.Time `json:"at"`
	Reason string     `json:"reason"`
}

// PreviewOffsetReset returns where each partition would start reading after a reset, without storing it.
func (h *Handler) PreviewOffsetReset(c *gin.Context) {
	var request offsetResetRequest
	if err := httpserver.DecodeJSONBody(c.Request, &request); err != nil {
		h.writeError(c, "decode offset reset preview failed", err)
		return
	}
	reset, err := h.service.PreviewOffsetReset(c.Request.Context(), request.Target, request.At)
	if err != nil {
		h.writeError(c, "preview offset reset failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, reset)
}

// CreateOffsetReset stores a reset; the next INGEST run reads from it.
func (h *Handler) CreateOffsetReset(c *gin.Context) {
	var request offsetResetRequest
	if err := httpserver.DecodeJSONBody(c.Request, &request); err != nil {
		h.writeError(c, "decode offset reset failed", err)
		return
	}
	reset, err := h.service.CreateOffsetReset(c.Request.Context(), request.Target, request.At, request.Reason)
	if err != nil {
		h.writeError(c, "create offset reset failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusCreated, reset)
}

// ListOffsetResets returns the most recent resets, newest first.
func (h *Handler) ListOffsetResets(c *gin.Context) {
	resets, err := h.service.ListOffsetResets(c.Request.Context())
	if err != nil {
		h.writeError(c, "list offset resets failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, resets)
}

// backtestRequest is the body of `POST /backtests`.
type backtestRequest struct {
	Name      string     `json:"name"`
	From      *time.Time `json:"from"`
	To        *time.Time `json:"to"`
	StepHours *int64     `json:"step_hours"`
	// Parameters are flat config overrides for every run of the series, e.g. {"embedding_profile": "bge-m3"}.
	Parameters map[string]any `json:"parameters"`
}

// BacktestResponse is a series with its progress.
type BacktestResponse struct {
	model.BacktestSeries
	Total     int64 `json:"total"`
	Completed int64 `json:"completed"`
}

// newBacktestResponse adds progress counters to a series.
func newBacktestResponse(series model.BacktestSeries) BacktestResponse {
	series.Overrides = overridesOrEmpty(series.Overrides)
	return BacktestResponse{BacktestSeries: series, Total: series.Total(), Completed: series.Completed()}
}

// CreateBacktest accepts `{name, from, to, step_hours?, parameters?}`; step_hours defaults to 6.
func (h *Handler) CreateBacktest(c *gin.Context) {
	var request backtestRequest
	if err := httpserver.DecodeJSONBody(c.Request, &request); err != nil {
		h.writeError(c, "decode backtest failed", err)
		return
	}
	if request.From == nil || request.To == nil {
		h.writeError(c, "invalid backtest", model.NewValidationError("from", "from and to are required"))
		return
	}
	step := int64(6)
	if request.StepHours != nil {
		step = *request.StepHours
	}
	series, err := h.service.CreateBacktest(c.Request.Context(), request.Name, *request.From, *request.To, step, request.Parameters)
	if err != nil {
		h.writeError(c, "create backtest failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusCreated, newBacktestResponse(series))
}

// ListBacktests returns the most recent series, newest first.
func (h *Handler) ListBacktests(c *gin.Context) {
	all, err := h.service.ListBacktests(c.Request.Context())
	if err != nil {
		h.writeError(c, "list backtests failed", err)
		return
	}
	items := make([]BacktestResponse, 0, len(all))
	for _, series := range all {
		items = append(items, newBacktestResponse(series))
	}
	httpserver.WriteSuccess(c, http.StatusOK, items)
}

// GetBacktest returns one series.
func (h *Handler) GetBacktest(c *gin.Context) {
	series, err := h.service.GetBacktest(c.Request.Context(), c.Param("series_id"))
	if err != nil {
		h.writeError(c, "get backtest failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, newBacktestResponse(series))
}

// controlBacktest pauses, resumes or cancels a series.
func (h *Handler) controlBacktest(c *gin.Context, action string) {
	series, err := h.service.ControlBacktest(c.Request.Context(), c.Param("series_id"), action)
	if err != nil {
		h.writeError(c, "backtest control failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusAccepted, newBacktestResponse(series))
}

// GetClusterMap serves a bounded stored map; older runs receive a specific 404 envelope.
func (h *Handler) GetClusterMap(c *gin.Context) {
	result, err := h.service.GetClusterMap(c.Request.Context(), c.Param("run_id"))
	if err != nil {
		h.writeError(c, "get cluster map failed", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, result)
}
