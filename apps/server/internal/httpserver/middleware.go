package httpserver

import (
	cryptorand "crypto/rand"
	"fmt"
	"log/slog"
	"net/http"
	"runtime/debug"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
)

const requestIDKey = "request_id"

// RequestID preserves a valid request ID or generates one for request correlation.
func RequestID() gin.HandlerFunc {
	return func(c *gin.Context) {
		requestID := strings.TrimSpace(c.GetHeader("X-Request-ID"))
		if requestID == "" || len(requestID) > 128 {
			requestID = "req_" + cryptorand.Text()
		}

		c.Set(requestIDKey, requestID)
		c.Header("X-Request-ID", requestID)
		c.Next()
	}
}

// RequestIDFromContext returns the request correlation ID stored by middleware.
func RequestIDFromContext(c *gin.Context) string {
	requestID, exists := c.Get(requestIDKey)
	if !exists {
		return ""
	}

	value, ok := requestID.(string)
	if !ok {
		return ""
	}

	return value
}

// AccessLog records one structured completion event for every HTTP request.
func AccessLog(logger *slog.Logger) gin.HandlerFunc {
	return func(c *gin.Context) {
		startedAt := time.Now()
		c.Next()

		path := c.FullPath()
		if path == "" {
			path = c.Request.URL.Path
		}

		logger.InfoContext(
			c.Request.Context(),
			"HTTP request completed",
			"request_id", RequestIDFromContext(c),
			"method", c.Request.Method,
			"path", path,
			"status", c.Writer.Status(),
			"response_bytes", c.Writer.Size(),
			"duration_ms", time.Since(startedAt).Milliseconds(),
		)
	}
}

// Recovery catches handler panics, logs diagnostic context, and returns HTTP 500.
func Recovery(logger *slog.Logger) gin.HandlerFunc {
	return func(c *gin.Context) {
		defer func() {
			recovered := recover()
			if recovered == nil {
				return
			}

			logger.ErrorContext(
				c.Request.Context(),
				"panic recovered while serving HTTP request",
				"request_id", RequestIDFromContext(c),
				"panic", fmt.Sprint(recovered),
				"stack", string(debug.Stack()),
			)

			c.Abort()
			if !c.Writer.Written() {
				WriteError(
					c,
					http.StatusInternalServerError,
					ErrorCodeInternalServerError,
					"The server could not complete the request.",
					nil,
				)
			}
		}()

		c.Next()
	}
}
