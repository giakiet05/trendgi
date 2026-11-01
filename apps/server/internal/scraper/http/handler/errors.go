package handler

import (
	"errors"
	"log/slog"
	"net/http"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/http/dto"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/gin-gonic/gin"
)

// writeScraperError maps shared transport/domain errors into the public envelope.
func writeScraperError(c *gin.Context, logger *slog.Logger, operation string, source model.Source, err error) {
	var unknownField *httpserver.UnknownJSONFieldError
	var typeError *httpserver.JSONTypeError
	if errors.As(err, &unknownField) || errors.As(err, &typeError) || errors.Is(err, httpserver.ErrMalformedJSON) {
		httpserver.WriteJSONDecodeError(c, err)
		return
	}
	var requestError *dto.ValidationError
	var validationError *model.ValidationError
	if errors.As(err, &requestError) {
		httpserver.WriteError(c, http.StatusUnprocessableEntity, httpserver.ErrorCodeValidationFailed,
			"The request contains invalid values.", []httpserver.ErrorDetail{{Field: requestError.Field, Message: requestError.Message}})
		return
	}
	if errors.As(err, &validationError) {
		httpserver.WriteError(c, http.StatusUnprocessableEntity, httpserver.ErrorCodeValidationFailed,
			"The request contains invalid values.", []httpserver.ErrorDetail{{Field: validationError.Field, Message: validationError.Message}})
		return
	}
	switch {
	case errors.Is(err, model.ErrScraperNotFound):
		httpserver.WriteError(c, 404, httpserver.ErrorCodeScraperNotFound, "The scraper source was not found.", nil)
	case errors.Is(err, model.ErrSeedChannelNotFound):
		httpserver.WriteError(c, 404, httpserver.ErrorCodeSeedChannelNotFound, "The seed channel was not found.", nil)
	case errors.Is(err, model.ErrDuplicateSeedChannel):
		httpserver.WriteError(c, 409, httpserver.ErrorCodeDuplicateSeedChannel, "The source already contains this seed target.", nil)
	case errors.Is(err, model.ErrInvalidSeedChannelID):
		httpserver.WriteError(c, 400, httpserver.ErrorCodeMalformedRequest, "The seed channel ID must be a canonical UUIDv7.", nil)
	case errors.Is(err, model.ErrKeywordNotFound):
		httpserver.WriteError(c, 404, httpserver.ErrorCodeKeywordNotFound, "The keyword was not found.", nil)
	case errors.Is(err, model.ErrDuplicateKeyword):
		httpserver.WriteError(c, 409, httpserver.ErrorCodeDuplicateKeyword, "The source already contains this keyword.", nil)
	case errors.Is(err, model.ErrInvalidKeywordID):
		httpserver.WriteError(c, 400, httpserver.ErrorCodeMalformedRequest, "The keyword ID must be a canonical UUIDv7.", nil)
	case errors.Is(err, model.ErrSourceCapabilityUnsupported):
		httpserver.WriteError(c, 422, httpserver.ErrorCodeSourceCapabilityUnsupported, "The source does not support keywords.", nil)
	case errors.Is(err, model.ErrConfigRevisionConflict):
		httpserver.WriteError(c, 409, httpserver.ErrorCodeConfigRevisionConflict, "The scraper configuration has changed.", nil)
	case errors.Is(err, model.ErrDatabaseUnavailable):
		httpserver.WriteError(c, 503, httpserver.ErrorCodeDatabaseUnavailable, "The database is temporarily unavailable.", nil)
	default:
		logger.ErrorContext(c.Request.Context(), operation,
			"request_id", httpserver.RequestIDFromContext(c), "source", source, "error", err)
		httpserver.WriteError(c, 500, httpserver.ErrorCodeInternalServerError, "The server could not complete the request.", nil)
	}
}

// writeScraperQueryError maps invalid query fields to the distinct query error code.
func writeScraperQueryError(c *gin.Context, err error) {
	field, message := "query", "contains invalid parameters"
	var requestError *dto.ValidationError
	var validationError *model.ValidationError
	if errors.As(err, &requestError) {
		field, message = requestError.Field, requestError.Message
	} else if errors.As(err, &validationError) {
		field, message = validationError.Field, validationError.Message
	}
	httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeInvalidQueryParameter,
		"The query parameters are invalid.", []httpserver.ErrorDetail{{Field: field, Message: message}})
}
