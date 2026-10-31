package httpserver

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"mime"
	"net/http"
	"strconv"
	"strings"
)

// DecodeJSONBody decodes one closed JSON object from request into destination.
// It returns ErrUnsupportedMediaType for non-JSON content and classified JSON
// errors for invalid syntax, unknown fields, or incompatible field types.
func DecodeJSONBody(request *http.Request, destination any) error {
	if request == nil || request.Body == nil {
		return ErrMalformedJSON
	}

	mediaType, _, err := mime.ParseMediaType(request.Header.Get("Content-Type"))
	if err != nil || !isJSONMediaType(mediaType) {
		return ErrUnsupportedMediaType
	}

	return decodeJSONObject(request.Body, destination)
}

// DecodeJSONObject decodes one closed JSON object from data into destination.
// It is intended for nested raw objects that must distinguish omission from null.
func DecodeJSONObject(data []byte, destination any) error {
	return decodeJSONObject(bytes.NewReader(data), destination)
}

// isJSONMediaType reports whether mediaType represents JSON content.
func isJSONMediaType(mediaType string) bool {
	return mediaType == "application/json" || strings.HasSuffix(mediaType, "+json")
}

// decodeJSONObject validates a single object root before strict typed decoding.
func decodeJSONObject(reader io.Reader, destination any) error {
	decoder := json.NewDecoder(reader)
	var raw json.RawMessage
	if err := decoder.Decode(&raw); err != nil {
		return classifyJSONError(err)
	}
	if err := decoder.Decode(&struct{}{}); !errors.Is(err, io.EOF) {
		return ErrMalformedJSON
	}

	trimmed := bytes.TrimSpace(raw)
	if len(trimmed) < 2 || trimmed[0] != '{' || trimmed[len(trimmed)-1] != '}' {
		return ErrMalformedJSON
	}

	strictDecoder := json.NewDecoder(bytes.NewReader(trimmed))
	strictDecoder.DisallowUnknownFields()
	if err := strictDecoder.Decode(destination); err != nil {
		return classifyJSONError(err)
	}
	return nil
}

// classifyJSONError converts encoding/json errors into stable transport errors.
func classifyJSONError(err error) error {
	if err == nil {
		return nil
	}

	var typeError *json.UnmarshalTypeError
	if errors.As(err, &typeError) {
		field := typeError.Field
		if field == "" {
			field = "body"
		}
		return &JSONTypeError{Field: field}
	}

	const unknownFieldPrefix = "json: unknown field "
	if strings.HasPrefix(err.Error(), unknownFieldPrefix) {
		quotedField := strings.TrimPrefix(err.Error(), unknownFieldPrefix)
		field, unquoteErr := strconv.Unquote(quotedField)
		if unquoteErr == nil {
			return &UnknownJSONFieldError{Field: field}
		}
	}

	return ErrMalformedJSON
}
