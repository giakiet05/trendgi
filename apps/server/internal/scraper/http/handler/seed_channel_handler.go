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

// SeedChannelService declares the operations consumed by the seed HTTP adapter.
type SeedChannelService interface {
	// ListSeedChannels returns the requested source-owned page.
	ListSeedChannels(context.Context, model.Source, model.SeedChannelListOptions) (model.SeedChannelPage, error)
	// CreateSeedChannel validates and persists one new seed.
	CreateSeedChannel(context.Context, model.Source, model.SeedChannelReplacement) (model.SeedChannel, error)
	// ReplaceSeedChannel replaces an existing seed under its owning source.
	ReplaceSeedChannel(context.Context, model.Source, string, model.SeedChannelReplacement) (model.SeedChannel, error)
	// DeleteSeedChannel permanently removes a seed under its owning source.
	DeleteSeedChannel(context.Context, model.Source, string) error
}

// SeedChannelHandler serves source-specific seed list, create, and replace requests.
type SeedChannelHandler struct {
	service SeedChannelService
	logger  *slog.Logger
}

// NewSeedChannelHandler creates a handler; missing dependencies return an error.
func NewSeedChannelHandler(service SeedChannelService, logger *slog.Logger) (*SeedChannelHandler, error) {
	if service == nil {
		return nil, errors.New("seed channel service is required")
	}
	if logger == nil {
		return nil, errors.New("logger is required")
	}
	return &SeedChannelHandler{service: service, logger: logger}, nil
}

// List validates query parameters and returns a source-scoped paginated list.
func (h *SeedChannelHandler) List(c *gin.Context) {
	source := model.Source(c.Param("source"))
	if !source.IsValid() {
		writeScraperError(c, h.logger, "list seed channels failed", source, model.ErrScraperNotFound)
		return
	}
	if c.Request.ContentLength != 0 || len(c.Request.TransferEncoding) > 0 {
		httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeMalformedRequest, "GET requests must not contain a body.", nil)
		return
	}
	query, err := dto.ParseSeedChannelQuery(c.Request.URL.RawQuery)
	if err != nil {
		writeScraperQueryError(c, err)
		return
	}
	page, err := h.service.ListSeedChannels(c.Request.Context(), source, query)
	if err != nil {
		writeScraperError(c, h.logger, "list seed channels failed", source, err)
		return
	}
	items := make([]dto.SeedChannelResponse, 0, len(page.Items))
	for _, seed := range page.Items {
		items = append(items, dto.NewSeedChannelResponse(seed))
	}
	totalPages := page.TotalItems / query.PageSize
	if page.TotalItems%query.PageSize != 0 {
		totalPages++
	}
	httpserver.WritePage(c, http.StatusOK, items, httpserver.PageMeta{
		Number: query.PageNumber, Size: query.PageSize,
		TotalItems: page.TotalItems, TotalPages: totalPages,
	})
}

// Create validates a full seed body and returns its resource location.
func (h *SeedChannelHandler) Create(c *gin.Context) {
	h.writeSeed(c, false)
}

// Replace updates the full mutable representation of one source-owned seed.
func (h *SeedChannelHandler) Replace(c *gin.Context) {
	h.writeSeed(c, true)
}

// writeSeed shares strict input decoding and response mapping for POST and PUT.
func (h *SeedChannelHandler) writeSeed(c *gin.Context, replace bool) {
	source := model.Source(c.Param("source"))
	if !source.IsValid() {
		writeScraperError(c, h.logger, "write seed channel failed", source, model.ErrScraperNotFound)
		return
	}
	var request dto.SeedChannelRequest
	if err := httpserver.DecodeJSONBody(c.Request, &request); err != nil {
		httpserver.WriteJSONDecodeError(c, err)
		return
	}
	replacement, err := request.DecodeReplacement(source)
	if err != nil {
		writeScraperError(c, h.logger, "decode seed channel failed", source, err)
		return
	}
	var seed model.SeedChannel
	if replace {
		seed, err = h.service.ReplaceSeedChannel(c.Request.Context(), source, c.Param("seed_channel_id"), replacement)
	} else {
		seed, err = h.service.CreateSeedChannel(c.Request.Context(), source, replacement)
	}
	if err != nil {
		writeScraperError(c, h.logger, "write seed channel failed", source, err)
		return
	}
	status := http.StatusOK
	if !replace {
		status = http.StatusCreated
		c.Header("Location", "/api/v1/admin/scrapers/"+string(source)+"/seed-channels/"+seed.ID)
	}
	httpserver.WriteSuccess(c, status, dto.NewSeedChannelResponse(seed))
}

// Delete permanently removes a seed and answers `{id, deleted: true}`.
func (h *SeedChannelHandler) Delete(c *gin.Context) {
	source := model.Source(c.Param("source"))
	seedID := c.Param("seed_channel_id")
	if err := h.service.DeleteSeedChannel(c.Request.Context(), source, seedID); err != nil {
		writeScraperError(c, h.logger, "delete seed channel failed", source, err)
		return
	}
	h.logger.InfoContext(c.Request.Context(), "seed channel deleted", "source", source, "seed_channel_id", seedID)
	httpserver.WriteSuccess(c, http.StatusOK, dto.DeletedResponse{ID: seedID, Deleted: true})
}
