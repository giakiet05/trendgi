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

// writeScraperError maps shared transport/domain errors into the public envelope.
func writeScraperError(c *gin.Context, logger *slog.Logger, operation string, source model.Source, err error) {
	var unknownField *httpserver.UnknownJSONFieldError
	var typeError *httpserver.JSONTypeError
	if errors.Is(err, httpserver.ErrUnsupportedMediaType) {
		// A missing or non-JSON Content-Type is the client's mistake, not a server failure (it used to fall through to 500).
		httpserver.WriteError(c, http.StatusUnsupportedMediaType, httpserver.ErrorCodeMalformedRequest, "The request body must be JSON.", nil)
		return
	}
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
	case errors.Is(err, model.ErrControlConflict):
		httpserver.WriteError(c, 409, httpserver.ErrorCodeControlConflict, "The run state or control revision has changed.", nil)
	case errors.Is(err, model.ErrScraperRunNotFound):
		httpserver.WriteError(c, 404, httpserver.ErrorCodeScraperRunNotFound, "The scraper run was not found.", nil)
	case errors.Is(err, model.ErrInvalidRunID), errors.Is(err, model.ErrInvalidCommandID):
		httpserver.WriteError(c, 400, httpserver.ErrorCodeMalformedRequest, "The run ID and Idempotency-Key must be canonical UUIDv7 values.", nil)
	case errors.Is(err, model.ErrIdempotencyKeyReused):
		httpserver.WriteError(c, 409, httpserver.ErrorCodeIdempotencyKeyReused, "The idempotency key belongs to another command.", nil)
	case errors.Is(err, model.ErrScraperRunAlreadyActive):
		httpserver.WriteError(c, 409, httpserver.ErrorCodeScraperRunAlreadyActive, "The scraper already has an active run.", nil)
	case errors.Is(err, model.ErrScraperDisabled):
		httpserver.WriteError(c, 409, httpserver.ErrorCodeScraperDisabled, "The scraper is disabled.", nil)
	case errors.Is(err, model.ErrNoActiveTargets):
		httpserver.WriteError(c, 409, httpserver.ErrorCodeNoActiveTargets, "The scraper has no active targets.", nil)
	case errors.Is(err, model.ErrScraperUnavailable):
		httpserver.WriteError(c, 503, httpserver.ErrorCodeScraperUnavailable, "The scraper could not confirm the command.", nil)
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
	case errors.Is(err, context.Canceled):
		// Client disconnected before the response completed; avoid noisy 500 error logs.
		return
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
