package archive

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"strconv"
	"strings"

	"github.com/giakiet05/thesis/apps/server/internal/archivewire"
	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/giakiet05/thesis/apps/server/internal/runlogs"
	"github.com/gin-gonic/gin"
)

// Operations are the service calls the handler uses.
type Operations interface {
	GetSettings(ctx context.Context) (SettingsView, error)
	UpdateSettings(ctx context.Context, expectedRevision int64, next Settings) (SettingsView, error)
	SetPaused(ctx context.Context, paused bool) (SettingsView, error)
	StartRun(ctx context.Context, steps []archivewire.StepType) (Run, error)
	StartRestore(ctx context.Context, request RestoreRequest) (Run, error)
	Cancel(ctx context.Context, id string) (Run, error)
	GetRun(ctx context.Context, id string) (Run, error)
	ListRuns(ctx context.Context, limit int64) ([]Run, error)
	Backups(ctx context.Context) ([]archivewire.Backup, error)
	Storage(ctx context.Context, days int) (StorageView, error)
}

// Handler serves the archive endpoints.
type Handler struct {
	ops    Operations
	logs   *runlogs.Handler
	logger *slog.Logger
}

// NewHandler rejects missing dependencies.
func NewHandler(ops Operations, logs *runlogs.Handler, logger *slog.Logger) (*Handler, error) {
	if ops == nil || logs == nil || logger == nil {
		return nil, errors.New("archive operations, run log handler and logger are required")
	}
	return &Handler{ops: ops, logs: logs, logger: logger}, nil
}

// RegisterRoutes attaches the endpoints to the `/archive` group. Reads are GET (viewer); every change
// is POST or PUT (admin), so the role middleware of plan section 3.15 can split them by method.
//
//	GET  /settings            settings and next scheduled run
//	PUT  /settings            replace editable settings at expected_revision
//	POST /schedule/pause      pause the daily schedule
//	POST /schedule/resume     resume it (slots that passed while paused are not run)
//	GET  /runs?limit=         newest runs
//	POST /runs                run now: {"steps": [...]}
//	GET  /runs/:id            one run
//	GET  /runs/:id/logs       its log lines (run log query parameters)
//	POST /runs/:id/cancel     stop before the next step
//	GET  /backups             Mongo backups on the remote
//	POST /restore             restore run: {"backup", "media", "from", "to", "confirm": "RESTORE"}
//	GET  /storage?days=       storage measurements for the chart
func RegisterRoutes(group *gin.RouterGroup, h *Handler) error {
	if group == nil || h == nil {
		return errors.New("archive route group and handler are required")
	}
	group.GET("/settings", h.getSettings)
	group.PUT("/settings", h.updateSettings)
	group.POST("/schedule/pause", h.setPaused(true))
	group.POST("/schedule/resume", h.setPaused(false))
	group.GET("/runs", h.listRuns)
	group.POST("/runs", h.startRun)
	group.GET("/runs/:run_id", h.getRun)
	group.GET("/runs/:run_id/logs", h.logs.ListFor(runlogs.KindArchive))
	group.POST("/runs/:run_id/cancel", h.cancel)
	group.GET("/backups", h.backups)
	group.POST("/restore", h.restore)
	group.GET("/storage", h.storage)
	return nil
}

// settingsBody is the PUT /settings body.
type settingsBody struct {
	ExpectedRevision int64  `json:"expected_revision"`
	DailyTime        string `json:"daily_time"`
	Timezone         string `json:"timezone"`
	RetentionDaily   int    `json:"retention_daily"`
	RetentionWeekly  int    `json:"retention_weekly"`
	MediaHotDays     int    `json:"media_hot_days"`
	CleanupEnabled   bool   `json:"cleanup_enabled"`
}

// getSettings returns the settings.
func (h *Handler) getSettings(c *gin.Context) {
	view, err := h.ops.GetSettings(c.Request.Context())
	h.respond(c, http.StatusOK, view, err)
}

// updateSettings replaces the editable settings.
func (h *Handler) updateSettings(c *gin.Context) {
	var body settingsBody
	if !h.decode(c, &body) {
		return
	}
	view, err := h.ops.UpdateSettings(c.Request.Context(), body.ExpectedRevision, Settings{DailyTime: body.DailyTime, Timezone: body.Timezone,
		RetentionDaily: body.RetentionDaily, RetentionWeekly: body.RetentionWeekly, MediaHotDays: body.MediaHotDays, CleanupEnabled: body.CleanupEnabled})
	h.respond(c, http.StatusOK, view, err)
}

// setPaused returns the pause or resume handler.
func (h *Handler) setPaused(paused bool) gin.HandlerFunc {
	return func(c *gin.Context) {
		view, err := h.ops.SetPaused(c.Request.Context(), paused)
		h.respond(c, http.StatusOK, view, err)
	}
}

// listRuns returns the newest runs (limit 1 to 100, default 30).
func (h *Handler) listRuns(c *gin.Context) {
	limit := int64(30)
	if raw := strings.TrimSpace(c.Query("limit")); raw != "" {
		value, err := strconv.ParseInt(raw, 10, 64)
		if err != nil || value < 1 || value > 100 {
			httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeInvalidQueryParameter, "limit must be between 1 and 100",
				[]httpserver.ErrorDetail{{Field: "limit", Message: "must be between 1 and 100"}})
			return
		}
		limit = value
	}
	runs, err := h.ops.ListRuns(c.Request.Context(), limit)
	h.respond(c, http.StatusOK, runs, err)
}

// startRun creates a manual run.
func (h *Handler) startRun(c *gin.Context) {
	var body struct {
		Steps []archivewire.StepType `json:"steps"`
	}
	if !h.decode(c, &body) {
		return
	}
	run, err := h.ops.StartRun(c.Request.Context(), body.Steps)
	h.respond(c, http.StatusAccepted, run, err)
}

// getRun returns one run.
func (h *Handler) getRun(c *gin.Context) {
	run, err := h.ops.GetRun(c.Request.Context(), c.Param("run_id"))
	h.respond(c, http.StatusOK, run, err)
}

// cancel requests cancellation.
func (h *Handler) cancel(c *gin.Context) {
	run, err := h.ops.Cancel(c.Request.Context(), c.Param("run_id"))
	h.respond(c, http.StatusOK, run, err)
}

// backups lists the backups on the remote.
func (h *Handler) backups(c *gin.Context) {
	items, err := h.ops.Backups(c.Request.Context())
	h.respond(c, http.StatusOK, items, err)
}

// restore creates a restore run.
func (h *Handler) restore(c *gin.Context) {
	var body RestoreRequest
	if !h.decode(c, &body) {
		return
	}
	run, err := h.ops.StartRestore(c.Request.Context(), body)
	if err == nil {
		h.logger.WarnContext(c.Request.Context(), "archive restore requested", "run_id", run.ID, "backup", body.Backup, "media", body.Media)
	}
	h.respond(c, http.StatusAccepted, run, err)
}

// storage returns the measurements of the last days (1 to 365, default 30).
func (h *Handler) storage(c *gin.Context) {
	days := 30
	if raw := strings.TrimSpace(c.Query("days")); raw != "" {
		value, err := strconv.Atoi(raw)
		if err != nil || value < 1 || value > 365 {
			httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeInvalidQueryParameter, "days must be between 1 and 365",
				[]httpserver.ErrorDetail{{Field: "days", Message: "must be between 1 and 365"}})
			return
		}
		days = value
	}
	view, err := h.ops.Storage(c.Request.Context(), days)
	h.respond(c, http.StatusOK, view, err)
}

// decode reads a JSON body or writes a 400.
func (h *Handler) decode(c *gin.Context, destination any) bool {
	if err := httpserver.DecodeJSONBody(c.Request, destination); err != nil {
		httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeMalformedRequest, "The request body must be a valid JSON object.", nil)
		return false
	}
	return true
}

// respond maps domain errors to the public error envelope.
func (h *Handler) respond(c *gin.Context, status int, data any, err error) {
	var invalid ValidationError
	switch {
	case err == nil:
		httpserver.WriteSuccess(c, status, data)
	case errors.As(err, &invalid):
		httpserver.WriteError(c, http.StatusUnprocessableEntity, httpserver.ErrorCodeValidationFailed, invalid.Error(),
			[]httpserver.ErrorDetail{{Field: invalid.Field, Message: invalid.Message}})
	case errors.Is(err, ErrConfirmation):
		httpserver.WriteError(c, http.StatusUnprocessableEntity, httpserver.ErrorCodeConfirmationRequired, "Type RESTORE to confirm the restore.",
			[]httpserver.ErrorDetail{{Field: "confirm", Message: "must be RESTORE"}})
	case errors.Is(err, ErrRunNotFound):
		httpserver.WriteError(c, http.StatusNotFound, httpserver.ErrorCodeArchiveRunNotFound, "Archive run not found.", nil)
	case errors.Is(err, ErrRunActive):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodeArchiveRunActive, "Another archive or restore run is active.", nil)
	case errors.Is(err, ErrRevisionConflict):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodeConfigRevisionConflict, "The archive settings changed; reload and try again.", nil)
	case errors.Is(err, ErrArchiverUnavailable), errors.Is(err, ErrArchiverBusy), errors.Is(err, ErrArchiverRejected):
		h.logger.WarnContext(c.Request.Context(), "archiver request failed", "path", c.FullPath(), "error", err)
		httpserver.WriteError(c, http.StatusBadGateway, httpserver.ErrorCodeArchiverUnavailable, "The archiver or its remote is unavailable.", nil)
	default:
		h.logger.ErrorContext(c.Request.Context(), "archive request failed", "path", c.FullPath(), "error", err)
		httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable, "Archive data is unavailable.", nil)
	}
}
