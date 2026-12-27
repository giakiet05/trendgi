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

// RunService declares manual command and run-history operations consumed by HTTP.
type RunService interface {
	CreateManual(context.Context, model.Source, string, model.RunTargetScope) (model.ScraperRun, bool, error)
	GetRun(context.Context, string) (model.ScraperRun, error)
	ListRuns(context.Context, model.RunListOptions) (model.RunPage, error)
	ListRunDays(context.Context, model.RunListOptions) (model.RunDayPage, error)
}

// RunHandler serves manual dispatch, detail, and filtered run-history endpoints.
type RunHandler struct {
	service RunService
	logger  *slog.Logger
}

// NewRunHandler rejects missing dependencies without performing any I/O.
func NewRunHandler(service RunService, logger *slog.Logger) (*RunHandler, error) {
	if service == nil || logger == nil {
		return nil, errors.New("run service and logger are required")
	}
	return &RunHandler{service: service, logger: logger}, nil
}

// Create requires one UUIDv7 idempotency key and an empty request body.
func (h *RunHandler) Create(c *gin.Context) {
	h.create(c, model.RunTargetsAll)
}

// CreateSeeds dispatches only active seeds with the same command validation.
func (h *RunHandler) CreateSeeds(c *gin.Context) {
	h.create(c, model.RunTargetsSeeds)
}

// CreateKeywords dispatches only active keywords; News rejects this capability.
func (h *RunHandler) CreateKeywords(c *gin.Context) {
	h.create(c, model.RunTargetsKeywords)
}

// create validates the request and returns acceptance or an immutable scoped replay.
func (h *RunHandler) create(c *gin.Context, scope model.RunTargetScope) {
	source := model.Source(c.Param("source"))
	if !source.IsValid() {
		writeScraperError(c, h.logger, "create run failed", source, model.ErrScraperNotFound)
		return
	}
	if !emptyRunBody(c) {
		return
	}
	keys := c.Request.Header.Values("Idempotency-Key")
	if len(keys) != 1 {
		writeScraperError(c, h.logger, "create run failed", source, model.ErrInvalidCommandID)
		return
	}
	run, created, err := h.service.CreateManual(c.Request.Context(), source, keys[0], scope)
	if err != nil {
		writeScraperError(c, h.logger, "create run failed", source, err)
		return
	}
	status := http.StatusOK
	if created {
		status = http.StatusAccepted
		c.Header("Location", "/api/v1/admin/scrapers/runs/"+run.ID)
	}
	httpserver.WriteSuccess(c, status, dto.NewRunResponse(run))
}

// Get returns persisted detail and reconciles an active poll before responding.
func (h *RunHandler) Get(c *gin.Context) {
	if !emptyRunBody(c) {
		return
	}
	run, err := h.service.GetRun(c.Request.Context(), c.Param("run_id"))
	if err != nil {
		writeScraperError(c, h.logger, "get run failed", "", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, dto.NewRunResponse(run))
}

// List returns a stable paginated history filtered across supported sources.
func (h *RunHandler) List(c *gin.Context) {
	if !emptyRunBody(c) {
		return
	}
	query, err := dto.ParseRunQuery(c.Request.URL.RawQuery)
	if err != nil {
		writeScraperQueryError(c, err)
		return
	}
	page, err := h.service.ListRuns(c.Request.Context(), query)
	if err != nil {
		writeScraperError(c, h.logger, "list runs failed", "", err)
		return
	}
	items := make([]dto.RunResponse, 0, len(page.Items))
	for _, run := range page.Items {
		items = append(items, dto.NewRunResponse(run))
	}
	pages := page.TotalItems / query.PageSize
	if page.TotalItems%query.PageSize != 0 {
		pages++
	}
	httpserver.WritePage(c, http.StatusOK, items, httpserver.PageMeta{Number: query.PageNumber, Size: query.PageSize, TotalItems: page.TotalItems, TotalPages: pages})
}

// ListDays returns the run history summed by local calendar day and source, with the filters of List.
func (h *RunHandler) ListDays(c *gin.Context) {
	if !emptyRunBody(c) {
		return
	}
	query, err := dto.ParseRunQuery(c.Request.URL.RawQuery)
	if err != nil {
		writeScraperQueryError(c, err)
		return
	}
	page, err := h.service.ListRunDays(c.Request.Context(), query)
	if err != nil {
		writeScraperError(c, h.logger, "list run days failed", "", err)
		return
	}
	items := make([]dto.RunDayResponse, 0, len(page.Items))
	for _, day := range page.Items {
		items = append(items, dto.NewRunDayResponse(day))
	}
	pages := (page.TotalItems + query.PageSize - 1) / query.PageSize
	httpserver.WritePage(c, http.StatusOK, items, httpserver.PageMeta{Number: query.PageNumber, Size: query.PageSize, TotalItems: page.TotalItems, TotalPages: pages})
}

// emptyRunBody rejects any request body, including chunked payloads.
func emptyRunBody(c *gin.Context) bool {
	if c.Request.ContentLength != 0 || len(c.Request.TransferEncoding) > 0 {
		httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeMalformedRequest, "This endpoint does not accept a request body.", nil)
		return false
	}
	return true
}

// Control validates the closed revision body and requests an asynchronous action.
func (h *RunHandler) Control(c *gin.Context) {
	var input struct {
		Expected *int64 `json:"expected_control_revision"`
	}
	if err := httpserver.DecodeJSONBody(c.Request, &input); err != nil {
		writeScraperError(c, h.logger, "decode run control failed", "", err)
		return
	}
	if input.Expected == nil || *input.Expected < 0 {
		writeScraperError(c, h.logger, "invalid run control", "", model.NewValidationError("expected_control_revision", "is required and must be non-negative"))
		return
	}
	service, ok := h.service.(interface {
		ControlRun(context.Context, string, string, int64) (model.ScraperRun, error)
	})
	if !ok {
		writeScraperError(c, h.logger, "control unavailable", "", errors.New("run control service is unavailable"))
		return
	}
	run, err := service.ControlRun(c.Request.Context(), c.Param("run_id"), c.Param("action"), *input.Expected)
	if err != nil {
		writeScraperError(c, h.logger, "control run failed", "", err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusAccepted, dto.NewRunResponse(run))
}
