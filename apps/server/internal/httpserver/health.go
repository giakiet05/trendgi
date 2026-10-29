package httpserver

import (
	"context"
	"log/slog"
	"net/http"
	"time"

	"github.com/gin-gonic/gin"
)

// ReadinessChecker verifies one dependency required to serve application traffic.
type ReadinessChecker interface {
	Name() string
	Check(ctx context.Context) error
}

// ProbeHandler serves liveness and readiness deployment probes.
type ProbeHandler struct {
	logger  *slog.Logger
	timeout time.Duration
	checks  []ReadinessChecker
}

// NewProbeHandler creates a probe handler with an isolated readiness-check list.
func NewProbeHandler(logger *slog.Logger, timeout time.Duration, checks []ReadinessChecker) *ProbeHandler {
	return &ProbeHandler{
		logger:  logger,
		timeout: timeout,
		checks:  append([]ReadinessChecker(nil), checks...),
	}
}

// Health reports whether the server process can handle HTTP requests.
func (h *ProbeHandler) Health(c *gin.Context) {
	c.JSON(http.StatusOK, gin.H{
		"status":  "alive",
		"service": "server",
	})
}

// Ready verifies required dependencies and reports whether traffic can be served.
func (h *ProbeHandler) Ready(c *gin.Context) {
	ctx, cancel := context.WithTimeout(c.Request.Context(), h.timeout)
	defer cancel()

	for _, check := range h.checks {
		if err := check.Check(ctx); err != nil {
			h.logger.WarnContext(
				c.Request.Context(),
				"readiness check failed",
				"dependency", check.Name(),
				"error", err,
			)

			c.JSON(http.StatusServiceUnavailable, gin.H{
				"status":  "not_ready",
				"service": "server",
			})
			return
		}
	}

	c.JSON(http.StatusOK, gin.H{
		"status":  "ready",
		"service": "server",
	})
}
