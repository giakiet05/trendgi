package notify

import (
	"context"
	"errors"
	"log/slog"
	"net/http"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/gin-gonic/gin"
)

// Operations defines the service contract exposed over HTTP.
type Operations interface {
	GetSettings(ctx context.Context) (SettingsView, error)
	UpdateSettings(ctx context.Context, expectedRevision int64, update SettingsUpdate) (SettingsView, error)
	SendTest(ctx context.Context) (SendReport, error)
	SendDigestNow(ctx context.Context) (SendReport, error)
}

// Handler serves notification management routes under `/api/v1/admin/notifications`.
type Handler struct {
	ops    Operations
	logger *slog.Logger
}

// NewHandler rejects missing dependencies.
func NewHandler(ops Operations, logger *slog.Logger) (*Handler, error) {
	if ops == nil || logger == nil {
		return nil, errors.New("notification operations and logger are required")
	}
	return &Handler{ops: ops, logger: logger}, nil
}

// RegisterRoutes mounts the notification endpoints on `/notifications`.
// GET is readable by viewers; PUT and POST require ADMIN through the shared auth middleware.
//
//	GET  /settings   current settings, env readiness, next digest run and last delivery state
//	PUT  /settings   update editable settings at expected_revision
//	POST /test       send a test notification to all enabled channels
func RegisterRoutes(group *gin.RouterGroup, h *Handler) error {
	if group == nil || h == nil {
		return errors.New("notification route group and handler are required")
	}
	group.GET("/settings", h.getSettings)
	group.PUT("/settings", h.updateSettings)
	group.POST("/test", h.sendTest)
	group.POST("/digest", h.sendDigestNow)
	return nil
}

type updateSettingsRequest struct {
	ExpectedRevision int64          `json:"expected_revision"`
	EmailEnabled     bool           `json:"email_enabled"`
	EmailRecipients  []string       `json:"email_recipients"`
	TelegramEnabled  bool           `json:"telegram_enabled"`
	TelegramChatIDs  []string       `json:"telegram_chat_ids"`
	OnAutoApprove    bool           `json:"on_auto_approve"`
	OnAlerts         bool           `json:"on_alerts"`
	OnNewTrend       bool           `json:"on_new_trend"`
	OnRunSummary     *bool          `json:"on_run_summary"`
	OnHighMemory     *bool          `json:"on_high_memory"`
	Digest           DigestSchedule `json:"digest"`
}

func (h *Handler) getSettings(c *gin.Context) {
	view, err := h.ops.GetSettings(c.Request.Context())
	h.respond(c, http.StatusOK, view, err)
}

func (h *Handler) updateSettings(c *gin.Context) {
	var body updateSettingsRequest
	if err := httpserver.DecodeJSONBody(c.Request, &body); err != nil {
		httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeMalformedRequest, "The request body must be a valid JSON object.", nil)
		return
	}
	onRunSummary := true
	if body.OnRunSummary != nil {
		onRunSummary = *body.OnRunSummary
	}
	onHighMemory := true
	if body.OnHighMemory != nil {
		onHighMemory = *body.OnHighMemory
	}
	view, err := h.ops.UpdateSettings(c.Request.Context(), body.ExpectedRevision, SettingsUpdate{
		EmailEnabled:    body.EmailEnabled,
		EmailRecipients: body.EmailRecipients,
		TelegramEnabled: body.TelegramEnabled,
		TelegramChatIDs: body.TelegramChatIDs,
		OnAutoApprove:   body.OnAutoApprove,
		OnAlerts:        body.OnAlerts,
		OnNewTrend:      body.OnNewTrend,
		OnRunSummary:    onRunSummary,
		OnHighMemory:    onHighMemory,
		Digest:          body.Digest,
	})
	h.respond(c, http.StatusOK, view, err)
}

func (h *Handler) sendTest(c *gin.Context) {
	report, err := h.ops.SendTest(c.Request.Context())
	h.respond(c, http.StatusOK, report, err)
}

func (h *Handler) sendDigestNow(c *gin.Context) {
	report, err := h.ops.SendDigestNow(c.Request.Context())
	h.respond(c, http.StatusOK, report, err)
}

func (h *Handler) respond(c *gin.Context, status int, data any, err error) {
	var invalid ValidationError
	switch {
	case err == nil:
		httpserver.WriteSuccess(c, status, data)
	case errors.Is(err, context.Canceled) && c.Request.Context().Err() != nil:
		h.logger.DebugContext(c.Request.Context(), "notification request abandoned by client", "path", c.FullPath())
	case errors.As(err, &invalid):
		httpserver.WriteError(c, http.StatusUnprocessableEntity, httpserver.ErrorCodeValidationFailed, invalid.Error(),
			[]httpserver.ErrorDetail{{Field: invalid.Field, Message: invalid.Message}})
	case errors.Is(err, ErrRevisionConflict):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodeNotificationConflict,
			"Notification settings changed concurrently; reload and try again.", nil)
	default:
		h.logger.ErrorContext(c.Request.Context(), "notification request failed", "path", c.FullPath(), "error", err)
		httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable,
			"Notification settings are unavailable.", nil)
	}
}
