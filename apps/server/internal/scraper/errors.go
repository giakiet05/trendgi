package scraper

import (
	"errors"
	"fmt"
)

var (
	// ErrScraperNotFound indicates an unsupported source or missing configuration.
	ErrScraperNotFound = errors.New("scraper not found")
	// ErrConfigRevisionConflict indicates a stale expected configuration revision.
	ErrConfigRevisionConflict = errors.New("scraper config revision conflict")
	// ErrDatabaseUnavailable indicates that scraper control persistence is unavailable.
	ErrDatabaseUnavailable = errors.New("database unavailable")
)

// ValidationError describes one invalid business input field.
type ValidationError struct {
	Field   string
	Message string
}

// Error returns the field and validation failure description.
func (e *ValidationError) Error() string {
	return fmt.Sprintf("%s: %s", e.Field, e.Message)
}

// newValidationError returns a field-level business validation error.
func newValidationError(field string, message string) error {
	return &ValidationError{Field: field, Message: message}
}
