// Package httpserver provides the shared Gin router and HTTP infrastructure.
package httpserver

import (
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"time"

	"github.com/gin-gonic/gin"
)

// Dependencies contains shared dependencies required to build the HTTP router.
type Dependencies struct {
	Logger           *slog.Logger
	ReadinessTimeout time.Duration
	ReadinessChecks  []ReadinessChecker
}

// NewRouter builds the root HTTP handler, middleware chain, and deployment probes.
func NewRouter(deps Dependencies) (http.Handler, error) {
	if deps.Logger == nil {
		return nil, errors.New("logger is required")
	}
	if deps.ReadinessTimeout <= 0 {
		return nil, errors.New("readiness timeout must be positive")
	}

	gin.SetMode(gin.ReleaseMode)
	router := gin.New()
	if err := router.SetTrustedProxies(nil); err != nil {
		return nil, fmt.Errorf("disable trusted proxies: %w", err)
	}

	router.Use(
		Recovery(deps.Logger),
		RequestID(),
		AccessLog(deps.Logger),
	)

	probes := NewProbeHandler(
		deps.Logger,
		deps.ReadinessTimeout,
		deps.ReadinessChecks,
	)
	router.GET("/healthz", probes.Health)
	router.GET("/readyz", probes.Ready)

	return router, nil
}
