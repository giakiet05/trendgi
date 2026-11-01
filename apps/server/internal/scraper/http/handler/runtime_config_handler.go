package handler

import (
	"context"
	"errors"
	"log/slog"
	"net/http"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/http/dto"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/gin-gonic/gin"
)

// RuntimeConfigService supplies only the read operation consumed by this handler.
type RuntimeConfigService interface {
	GetRuntimeConfig(context.Context, model.Source) (model.RuntimeConfig, error)
}

// RuntimeConfigHandler exposes safe runtime defaults through the public control API.
type RuntimeConfigHandler struct {
	service RuntimeConfigService
	logger  *slog.Logger
}

// NewRuntimeConfigHandler rejects missing dependencies before route registration.
func NewRuntimeConfigHandler(service RuntimeConfigService, logger *slog.Logger) (*RuntimeConfigHandler, error) {
	if service == nil || logger == nil {
		return nil, errors.New("runtime config service and logger are required")
	}
	return &RuntimeConfigHandler{service: service, logger: logger}, nil
}

// GetRuntimeConfig rejects body/query inputs and returns defaults or a classified error.
func (h *RuntimeConfigHandler) GetRuntimeConfig(c *gin.Context) {
	if c.Request.URL.RawQuery != "" || c.Request.ContentLength != 0 {
		httpserver.WriteError(c, 400, httpserver.ErrorCodeMalformedRequest, "This operation accepts no body or query parameters.", nil)
		return
	}
	source := model.Source(c.Param("source"))
	result, err := h.service.GetRuntimeConfig(c.Request.Context(), source)
	if err != nil {
		writeScraperError(c, h.logger, "runtime config request failed", source, err)
		return
	}
	c.Header("Cache-Control", "no-store")
	httpserver.WriteSuccess(c, http.StatusOK, dto.NewRuntimeConfigResponse(result))
}
