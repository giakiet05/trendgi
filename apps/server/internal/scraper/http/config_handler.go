package scraperhttp

import (
	"context"
	"errors"
	"log/slog"
	"net/http"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/giakiet05/thesis/apps/server/internal/scraper"
	"github.com/gin-gonic/gin"
)

// ConfigService defines the config operations required by the HTTP handler.
type ConfigService interface {
	// GetConfig returns the current config for one source.
	GetConfig(ctx context.Context, source scraper.Source) (scraper.ScraperConfig, error)
	// ReplaceConfig validates and replaces mutable config fields at one revision.
	ReplaceConfig(
		ctx context.Context,
		source scraper.Source,
		expectedRevision int64,
		replacement scraper.ConfigReplacement,
	) (scraper.ScraperConfig, error)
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
	source := scraper.Source(c.Param("source"))
	config, err := h.service.GetConfig(c.Request.Context(), source)
	if err != nil {
		h.writeConfigError(c, source, err)
		return
	}

	httpserver.WriteSuccess(c, http.StatusOK, newConfigResponse(config))
}

// ReplaceConfig strictly decodes and replaces one scraper configuration.
func (h *ConfigHandler) ReplaceConfig(c *gin.Context) {
	source := scraper.Source(c.Param("source"))

	var request replaceConfigRequest
	if err := httpserver.DecodeJSONBody(c.Request, &request); err != nil {
		httpserver.WriteJSONDecodeError(c, err)
		return
	}

	expectedRevision, replacement, err := request.decodeReplacement()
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

	httpserver.WriteSuccess(c, http.StatusOK, newConfigResponse(config))
}

// writeConfigError maps config transport and domain failures to public errors.
func (h *ConfigHandler) writeConfigError(c *gin.Context, source scraper.Source, err error) {
	var unknownField *httpserver.UnknownJSONFieldError
	var typeError *httpserver.JSONTypeError
	if errors.As(err, &unknownField) || errors.As(err, &typeError) || errors.Is(err, httpserver.ErrMalformedJSON) {
		httpserver.WriteJSONDecodeError(c, err)
		return
	}

	var requestError *requestValidationError
	if errors.As(err, &requestError) {
		httpserver.WriteError(
			c,
			http.StatusUnprocessableEntity,
			httpserver.ErrorCodeValidationFailed,
			"The request contains invalid values.",
			[]httpserver.ErrorDetail{{Field: requestError.Field, Message: requestError.Message}},
		)
		return
	}

	var validationError *scraper.ValidationError
	if errors.As(err, &validationError) {
		httpserver.WriteError(
			c,
			http.StatusUnprocessableEntity,
			httpserver.ErrorCodeValidationFailed,
			"The request contains invalid values.",
			[]httpserver.ErrorDetail{{Field: validationError.Field, Message: validationError.Message}},
		)
		return
	}

	switch {
	case errors.Is(err, scraper.ErrScraperNotFound):
		httpserver.WriteError(c, http.StatusNotFound, httpserver.ErrorCodeScraperNotFound, "The scraper source was not found.", nil)
	case errors.Is(err, scraper.ErrConfigRevisionConflict):
		httpserver.WriteError(c, http.StatusConflict, httpserver.ErrorCodeConfigRevisionConflict, "The scraper configuration has changed.", nil)
	case errors.Is(err, scraper.ErrDatabaseUnavailable):
		httpserver.WriteError(c, http.StatusServiceUnavailable, httpserver.ErrorCodeDatabaseUnavailable, "The database is temporarily unavailable.", nil)
	default:
		h.logger.ErrorContext(
			c.Request.Context(),
			"scraper config request failed",
			"request_id", httpserver.RequestIDFromContext(c),
			"source", source,
			"error", err,
		)
		httpserver.WriteError(c, http.StatusInternalServerError, httpserver.ErrorCodeInternalServerError, "The server could not complete the request.", nil)
	}
}
