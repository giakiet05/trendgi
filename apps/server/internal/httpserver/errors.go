package httpserver

import (
	"errors"
	"fmt"
	"net/http"

	"github.com/gin-gonic/gin"
)

var (
	// ErrMalformedJSON indicates invalid JSON syntax or a non-object root value.
	ErrMalformedJSON = errors.New("malformed JSON")
	// ErrUnsupportedMediaType indicates a request body that is not JSON.
	ErrUnsupportedMediaType = errors.New("unsupported media type")
)

// UnknownJSONFieldError identifies one field outside a closed JSON object.
type UnknownJSONFieldError struct {
	Field string
}

// Error returns the unknown JSON field description.
func (e *UnknownJSONFieldError) Error() string {
	return fmt.Sprintf("unknown JSON field %q", e.Field)
}

// JSONTypeError identifies one JSON field whose value has an invalid type.
type JSONTypeError struct {
	Field string
}

// Error returns the invalid JSON field type description.
func (e *JSONTypeError) Error() string {
	return fmt.Sprintf("invalid JSON type for field %q", e.Field)
}

// WriteJSONDecodeError maps shared JSON decoding failures to the public envelope.
func WriteJSONDecodeError(c *gin.Context, err error) {
	var unknownField *UnknownJSONFieldError
	if errors.As(err, &unknownField) {
		WriteError(
			c,
			http.StatusUnprocessableEntity,
			ErrorCodeValidationFailed,
			"The request contains invalid values.",
			[]ErrorDetail{{Field: unknownField.Field, Message: "is not allowed"}},
		)
		return
	}

	var typeError *JSONTypeError
	if errors.As(err, &typeError) {
		WriteError(
			c,
			http.StatusUnprocessableEntity,
			ErrorCodeValidationFailed,
			"The request contains invalid values.",
			[]ErrorDetail{{Field: typeError.Field, Message: "has an invalid type"}},
		)
		return
	}

	WriteError(
		c,
		http.StatusBadRequest,
		ErrorCodeMalformedRequest,
		"The request body must be one valid JSON object.",
		nil,
	)
}
