package httpserver

import (
	"github.com/gin-gonic/gin"
)

// ResponseMeta contains metadata shared by successful API responses.
type ResponseMeta struct {
	RequestID string    `json:"request_id,omitempty"`
	Page      *PageMeta `json:"page,omitempty"`
}

// PageMeta describes one numbered page and its matching collection size.
type PageMeta struct {
	Number     int64 `json:"number"`
	Size       int64 `json:"size"`
	TotalItems int64 `json:"total_items"`
	TotalPages int64 `json:"total_pages"`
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

// WritePage writes a collection response with page metadata and request correlation.
func WritePage(c *gin.Context, status int, data any, page PageMeta) {
	c.JSON(status, SuccessResponse{
		Success: true, Data: data,
		Meta: ResponseMeta{RequestID: RequestIDFromContext(c), Page: &page},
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
