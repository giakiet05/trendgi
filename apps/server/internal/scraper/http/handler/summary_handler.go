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

// SummaryService is the read-only source-summary dependency consumed by HTTP.
type SummaryService interface {
	List(context.Context) ([]model.ScraperSummary, error)
}

// SummaryHandler serves configuration/readiness projections for all sources.
type SummaryHandler struct {
	service SummaryService
	logger  *slog.Logger
}

// NewSummaryHandler rejects missing dependencies before routing.
func NewSummaryHandler(service SummaryService, logger *slog.Logger) (*SummaryHandler, error) {
	if service == nil || logger == nil {
		return nil, errors.New("summary service and logger are required")
	}
	return &SummaryHandler{service: service, logger: logger}, nil
}

// List rejects bodies and query fields and returns the four canonical summaries.
func (h *SummaryHandler) List(c *gin.Context) {
	if !emptyRunBody(c) {
		return
	}
	if c.Request.URL.RawQuery != "" {
		writeScraperQueryError(c, model.NewValidationError("query", "is not allowed"))
		return
	}
	items, err := h.service.List(c.Request.Context())
	if err != nil {
		writeScraperError(c, h.logger, "list scraper summaries failed", "", err)
		return
	}
	responses := make([]dto.SummaryResponse, 0, len(items))
	for _, item := range items {
		responses = append(responses, dto.NewSummaryResponse(item))
	}
	httpserver.WriteSuccess(c, http.StatusOK, responses)
}
