// Package dto defines public scraper request and response representations.
package dto

import (
	"errors"
	"fmt"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
)

// ValidationError identifies one invalid or missing transport field.
type ValidationError struct {
	Field   string
	Message string
}

// Error returns the request field and validation failure description.
func (e *ValidationError) Error() string {
	return fmt.Sprintf("%s: %s", e.Field, e.Message)
}

// newRequestValidationError creates one field-level transport validation error.
func newRequestValidationError(field string, message string) error {
	return &ValidationError{Field: field, Message: message}
}

// prefixJSONFieldError adds a nested object path to classified JSON field errors.
func prefixJSONFieldError(err error, prefix string) error {
	var unknownField *httpserver.UnknownJSONFieldError
	if errors.As(err, &unknownField) {
		return &httpserver.UnknownJSONFieldError{Field: prefix + "." + unknownField.Field}
	}
	var typeError *httpserver.JSONTypeError
	if errors.As(err, &typeError) {
		return &httpserver.JSONTypeError{Field: prefix + "." + typeError.Field}
	}
	return err
}
