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

// ConfigService defines the config operations required by the HTTP handler.
type ConfigService interface {
	// GetConfig returns the current config for one source.
	GetConfig(ctx context.Context, source model.Source) (model.ScraperConfig, error)
	// ReplaceConfig validates and replaces mutable config fields at one revision.
	ReplaceConfig(
		ctx context.Context,
		source model.Source,
		expectedRevision int64,
		replacement model.ConfigReplacement,
	) (model.ScraperConfig, error)
	// ReplaceSchedule validates and saves only the schedule at one revision, keeping the parameters.
	ReplaceSchedule(
		ctx context.Context,
		source model.Source,
		expectedRevision int64,
		schedule model.Schedule,
	) (model.ScraperConfig, error)
}

// ConfigHandler serves scraper configuration endpoints.
type ConfigHandler struct {
	service ConfigService
	logger  *slog.Logger
}

// NewConfigHandler creates a config handler with explicit dependencies.
// Nil services or loggers return an error.
func NewConfigHandler(service ConfigService, logger *slog.Logger) (*ConfigHandler, error) {
	if service == nil {
		return nil, errors.New("config service is required")
	}
	if logger == nil {
		return nil, errors.New("logger is required")
	}
	return &ConfigHandler{service: service, logger: logger}, nil
}

// GetConfig returns the current configuration for the source path parameter.
func (h *ConfigHandler) GetConfig(c *gin.Context) {
	source := model.Source(c.Param("source"))
	config, err := h.service.GetConfig(c.Request.Context(), source)
	if err != nil {
		h.writeConfigError(c, source, err)
		return
	}

	httpserver.WriteSuccess(c, http.StatusOK, dto.NewConfigResponse(config))
}

// ReplaceConfig strictly decodes and replaces one scraper configuration.
func (h *ConfigHandler) ReplaceConfig(c *gin.Context) {
	source := model.Source(c.Param("source"))

	var request dto.ReplaceConfigRequest
	if err := httpserver.DecodeJSONBody(c.Request, &request); err != nil {
		httpserver.WriteJSONDecodeError(c, err)
		return
	}

	expectedRevision, replacement, err := request.DecodeReplacement()
	if err != nil {
		h.writeConfigError(c, source, err)
		return
	}

	config, err := h.service.ReplaceConfig(
		c.Request.Context(),
		source,
		expectedRevision,
		replacement,
	)
	if err != nil {
		h.writeConfigError(c, source, err)
		return
	}

	httpserver.WriteSuccess(c, http.StatusOK, dto.NewConfigResponse(config))
}

// ReplaceSchedule strictly decodes `{expected_revision, schedule}` and saves the schedule of one scraper
// without touching its runtime overrides or enabled state.
func (h *ConfigHandler) ReplaceSchedule(c *gin.Context) {
	source := model.Source(c.Param("source"))

	var request dto.ReplaceScheduleRequest
	if err := httpserver.DecodeJSONBody(c.Request, &request); err != nil {
		httpserver.WriteJSONDecodeError(c, err)
		return
	}
	expectedRevision, schedule, err := request.DecodeSchedule()
	if err != nil {
		h.writeConfigError(c, source, err)
		return
	}
	config, err := h.service.ReplaceSchedule(c.Request.Context(), source, expectedRevision, schedule)
	if err != nil {
		h.writeConfigError(c, source, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, dto.NewConfigResponse(config))
}

// writeConfigError maps config transport and domain failures to public errors.
func (h *ConfigHandler) writeConfigError(c *gin.Context, source model.Source, err error) {
	writeScraperError(c, h.logger, "scraper config request failed", source, err)
}
