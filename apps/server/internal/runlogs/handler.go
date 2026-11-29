package runlogs

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"strconv"
	"strings"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/gin-gonic/gin"
)

// Reader lists run log lines.
type Reader interface {
	List(ctx context.Context, q Query) (Page, error)
}

// Handler serves the log endpoints of pipeline and scraper runs.
type Handler struct {
	reader Reader
	logger *slog.Logger
}

// NewHandler rejects missing dependencies without performing I/O.
func NewHandler(reader Reader, logger *slog.Logger) (*Handler, error) {
	if reader == nil || logger == nil {
		return nil, errors.New("run log reader and logger are required")
	}
	return &Handler{reader: reader, logger: logger}, nil
}

// RegisterRoutes adds `GET /runs/:run_id/logs` to the pipeline and scraper groups.
//
// Query parameters: `after` (line id cursor), `step`, `target`, `level` (minimum: INFO, WARNING, ERROR)
// and `limit` (1 to 1000, default 500).
func RegisterRoutes(pipeline, scrapers *gin.RouterGroup, h *Handler) error {
	if pipeline == nil || scrapers == nil || h == nil {
		return errors.New("run log route groups and handler are required")
	}
	pipeline.GET("/runs/:run_id/logs", h.list(KindPipeline))
	scrapers.GET("/runs/:run_id/logs", h.list(KindScraper))
	return nil
}

// ListFor returns the log endpoint of one run kind, for modules that register their own run routes.
func (h *Handler) ListFor(kind string) gin.HandlerFunc { return h.list(kind) }

// list returns the handler for one run kind.
func (h *Handler) list(kind string) gin.HandlerFunc {
	return func(c *gin.Context) {
		q := Query{RunID: strings.TrimSpace(c.Param("run_id")), Kind: kind, After: strings.TrimSpace(c.Query("after")),
			Step: strings.TrimSpace(c.Query("step")), Target: strings.TrimSpace(c.Query("target")),
			MinLevel: strings.ToUpper(strings.TrimSpace(c.Query("level")))}
		if raw := strings.TrimSpace(c.Query("limit")); raw != "" {
			limit, err := strconv.ParseInt(raw, 10, 64)
			if err != nil {
				httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeInvalidQueryParameter, "limit must be an integer",
					[]httpserver.ErrorDetail{{Field: "limit", Message: "must be an integer"}})
				return
			}
			q.Limit = limit
		}
		page, err := h.reader.List(c.Request.Context(), q)
		switch {
		case errors.Is(err, ErrInvalidQuery):
			httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeInvalidQueryParameter, err.Error(), nil)
		case err != nil:
			h.logger.ErrorContext(c.Request.Context(), "list run logs failed", "run_id", q.RunID, "kind", kind, "error", err)
			httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable, "Run logs are unavailable.", nil)
		default:
			httpserver.WriteSuccess(c, http.StatusOK, page)
		}
	}
}
