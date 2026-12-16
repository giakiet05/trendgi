package httpserver

import (
	"net/http"

	"github.com/gin-gonic/gin"
)

// ErrorCodeDevModeRequired rejects a development-only endpoint on a production-mode deployment (ADR-0020).
const ErrorCodeDevModeRequired ErrorCode = "DEV_MODE_REQUIRED"

// DevOnly returns middleware that rejects requests unless the deployment runs in dev mode.
//
// Parameters:
//   - devMode: whether the system mode is dev.
//
// Returns a handler that answers 403 DEV_MODE_REQUIRED in production mode and passes through in dev mode.
func DevOnly(devMode bool) gin.HandlerFunc {
	return func(c *gin.Context) {
		if devMode {
			c.Next()
			return
		}
		WriteError(c, http.StatusForbidden, ErrorCodeDevModeRequired, "This feature is only available in dev mode.", nil)
		c.Abort()
	}
}

// SystemInfo is the public description of the running deployment.
type SystemInfo struct {
	// Mode is the system mode, "dev" or "production".
	Mode string `json:"mode"`
	// BacktestEnabled reports whether admin backtest series and namespace previews are enabled.
	BacktestEnabled bool `json:"backtest_enabled"`
	// Version is the release tag the server runs, such as "v0.8.0"; "main" or "dev" outside a tagged release.
	Version string `json:"version"`
}

// RegisterSystemRoutes registers `GET /info`, which tells clients the system mode and version.
//
// Parameters:
//   - group: router group, mounted at /api/v1/admin/system.
//   - info: the deployment description to serve.
func RegisterSystemRoutes(group *gin.RouterGroup, info SystemInfo) {
	group.GET("/info", func(c *gin.Context) {
		WriteSuccess(c, http.StatusOK, info)
	})
}
