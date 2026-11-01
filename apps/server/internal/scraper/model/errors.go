package model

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
	// ErrSeedChannelNotFound indicates a missing seed under the requested source.
	ErrSeedChannelNotFound = errors.New("seed channel not found")
	// ErrDuplicateSeedChannel indicates an existing source and normalized target pair.
	ErrDuplicateSeedChannel = errors.New("duplicate seed channel")
	// ErrInvalidSeedChannelID indicates an ID outside the canonical UUIDv7 format.
	ErrInvalidSeedChannelID = errors.New("invalid seed channel ID")
	// ErrKeywordNotFound indicates a missing keyword under the requested source.
	ErrKeywordNotFound = errors.New("keyword not found")
	// ErrDuplicateKeyword indicates an existing source and normalized query pair.
	ErrDuplicateKeyword = errors.New("duplicate keyword")
	// ErrInvalidKeywordID indicates an ID outside the canonical UUIDv7 format.
	ErrInvalidKeywordID = errors.New("invalid keyword ID")
	// ErrSourceCapabilityUnsupported indicates a capability absent from a source.
	ErrSourceCapabilityUnsupported = errors.New("source capability unsupported")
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

// NewValidationError returns a field-level business validation error.
func NewValidationError(field string, message string) error {
	return &ValidationError{Field: field, Message: message}
}
