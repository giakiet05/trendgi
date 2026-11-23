package analytics

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"strings"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/mongo"
)

// Store reads the analytics snapshot and persists human topic review overrides.
type Store interface {
	Snapshot(context.Context, string) (Snapshot, error)
	SetTopicCategory(context.Context, string, *TopicCategory) (*TopicCategoryOverride, error)
}

// Handler serves `/api/v1/analytics`.
type Handler struct {
	store   Store
	logger  *slog.Logger
	devMode bool
}

// NewHandler rejects missing dependencies without I/O.
func NewHandler(store Store, logger *slog.Logger) (*Handler, error) {
	if store == nil || logger == nil {
		return nil, errors.New("analytics store and logger are required")
	}
	return &Handler{store: store, logger: logger}, nil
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
	return handler, nil
}

// RegisterRoutes attaches analytics endpoints to the supplied group.
func (h *Handler) RegisterRoutes(group *gin.RouterGroup) error {
	if h == nil || group == nil {
		return errors.New("analytics handler is not initialized")
	}
	group.GET("/snapshot", h.Snapshot)
	group.PATCH("/topics/:id/category", h.UpdateTopicCategory)
	return nil
}

// Snapshot returns topics, trends and evidence items in the dashboard's contract shape.
//
// `?namespace=<series>` reads a backtest series instead of live data; it is only allowed in dev mode.
func (h *Handler) Snapshot(c *gin.Context) {
	namespace := strings.TrimSpace(c.Query("namespace"))
	if namespace != "" && !h.devMode {
		httpserver.WriteError(c, http.StatusForbidden, httpserver.ErrorCodeDevModeRequired, "Backtest series can only be viewed in dev mode.", nil)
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
