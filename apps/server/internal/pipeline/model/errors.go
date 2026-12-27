package model

import (
	"errors"
	"fmt"
)

// Domain errors mapped to HTTP responses by the transport adapter.
var (
	ErrRunNotFound          = errors.New("pipeline run not found")
	ErrDocumentNotFound     = errors.New("item document not found")
	ErrInvalidID            = errors.New("identifier must be a canonical UUID")
	ErrInvalidCommandID     = errors.New("idempotency key must be a canonical UUIDv7")
	ErrIdempotencyKeyReused = errors.New("idempotency key belongs to another command")
	ErrRunAlreadyActive     = errors.New("another pipeline run is active")
	ErrControlConflict      = errors.New("pipeline run state or control revision conflicts")
	// ErrStepRetired rejects retrying a run whose unfinished step was removed from the pipeline definition.
	ErrStepRetired         = errors.New("pipeline step is no longer part of the pipeline definition")
	ErrDatabaseUnavailable = errors.New("database unavailable")
	// ErrRunDetailsExpired rejects pinning a run whose documents and clusters were already deleted.
	ErrRunDetailsExpired = errors.New("pipeline run details have expired")
	ErrWorkerUnavailable = errors.New("processor worker unavailable")
	ErrWorkerBusy        = errors.New("processor worker is busy")
	ErrJobNotFound       = errors.New("processor job not found")
	ErrJobRejected       = errors.New("processor rejected the job")
	// ErrProcessingNotConfigured rejects EVALUATE runs while PROCESSING_ENABLED is false.
	ErrProcessingNotConfigured = errors.New("processing stage is not configured")
	// ErrEvaluationOutOfOrder rejects an evaluation time earlier than the last completed one; trend state is sequential.
	ErrEvaluationOutOfOrder = errors.New("evaluation time is earlier than the last completed evaluation")
)

// ValidationError identifies one invalid request or query value.
type ValidationError struct {
	Field   string
	Message string
}

// Error renders the field and reason.
func (e *ValidationError) Error() string { return fmt.Sprintf("%s %s", e.Field, e.Message) }

// NewValidationError builds a ValidationError.
func NewValidationError(field, message string) error {
	return &ValidationError{Field: field, Message: message}
}
