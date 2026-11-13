package analytics

import (
	"context"
	"errors"
	"log/slog"
	"net/http"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/mongo"
)

// Reader returns the analytics snapshot.
type Reader interface {
	Snapshot(context.Context) (Snapshot, error)
}

// Handler serves `/api/v1/analytics`.
type Handler struct {
	reader Reader
	logger *slog.Logger
}

// NewHandler rejects missing dependencies without I/O.
func NewHandler(reader Reader, logger *slog.Logger) (*Handler, error) {
	if reader == nil || logger == nil {
		return nil, errors.New("analytics reader and logger are required")
	}
	return &Handler{reader: reader, logger: logger}, nil
}

// NewModule wires the repository and handler for a database.
func NewModule(database *mongo.Database, logger *slog.Logger) (*Handler, error) {
	repository, err := NewRepository(database)
	if err != nil {
		return nil, err
	}
	return NewHandler(repository, logger)
}

// RegisterRoutes attaches `GET /snapshot` to the supplied group.
func (h *Handler) RegisterRoutes(group *gin.RouterGroup) error {
	if h == nil || group == nil {
		return errors.New("analytics handler is not initialized")
	}
	group.GET("/snapshot", h.Snapshot)
	return nil
}

// Snapshot returns topics, trends and evidence items in the dashboard's contract shape.
func (h *Handler) Snapshot(c *gin.Context) {
	snapshot, err := h.reader.Snapshot(c.Request.Context())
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
