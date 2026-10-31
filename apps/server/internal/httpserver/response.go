package httpserver

import (
	"github.com/gin-gonic/gin"
)

// ResponseMeta contains metadata shared by successful API responses.
type ResponseMeta struct {
	RequestID string `json:"request_id,omitempty"`
}

// SuccessResponse is the shared envelope for body-bearing successful responses.
type SuccessResponse struct {
	Success bool         `json:"success"`
	Data    any          `json:"data"`
	Meta    ResponseMeta `json:"meta"`
}

// ErrorDetail identifies one invalid request field.
type ErrorDetail struct {
	Field   string `json:"field"`
	Message string `json:"message"`
}

// APIError contains the stable application error returned to clients.
type APIError struct {
	Code      ErrorCode     `json:"code"`
	Message   string        `json:"message"`
	Details   []ErrorDetail `json:"details,omitempty"`
	RequestID string        `json:"request_id,omitempty"`
}

// ErrorResponse is the shared envelope for failed API responses.
type ErrorResponse struct {
	Success bool     `json:"success"`
	Error   APIError `json:"error"`
}

// WriteSuccess writes a body-bearing response using the public success envelope.
func WriteSuccess(c *gin.Context, status int, data any) {
	c.JSON(status, SuccessResponse{
		Success: true,
		Data:    data,
		Meta: ResponseMeta{
			RequestID: RequestIDFromContext(c),
		},
	})
}

// WriteError writes a sanitized response using the public error envelope.
func WriteError(c *gin.Context, status int, code ErrorCode, message string, details []ErrorDetail) {
	c.JSON(status, ErrorResponse{
		Success: false,
		Error: APIError{
			Code:      code,
			Message:   message,
			Details:   details,
			RequestID: RequestIDFromContext(c),
		},
	})
}
