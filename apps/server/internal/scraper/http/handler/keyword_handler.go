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

// KeywordService declares the operations consumed by the keyword HTTP adapter.
type KeywordService interface {
	// ListKeywords returns a source-owned page or a validation/dependency error.
	ListKeywords(context.Context, model.Source, model.KeywordListOptions) (model.KeywordPage, error)
	// CreateKeyword normalizes and stores a user-created keyword.
	CreateKeyword(context.Context, model.Source, model.KeywordReplacement) (model.ScraperKeyword, error)
	// ReplaceKeyword updates mutable values without changing provenance.
	ReplaceKeyword(context.Context, model.Source, string, model.KeywordReplacement) (model.ScraperKeyword, error)
	// ArchiveKeyword moves a keyword into the archive, stopping collection.
	ArchiveKeyword(context.Context, model.Source, string) (model.ScraperKeyword, error)
	// RestoreKeyword activates an archived keyword and resets its TTL.
	RestoreKeyword(context.Context, model.Source, string) (model.ScraperKeyword, error)
	// DeleteKeyword permanently removes a keyword.
	DeleteKeyword(context.Context, model.Source, string) error
}

// KeywordHandler serves source-scoped keyword list, create, and replace routes.
type KeywordHandler struct {
	service KeywordService
	logger  *slog.Logger
}

// NewKeywordHandler constructs a handler; nil service or logger returns an error.
func NewKeywordHandler(service KeywordService, logger *slog.Logger) (*KeywordHandler, error) {
	if service == nil {
		return nil, errors.New("keyword service is required")
	}
	if logger == nil {
		return nil, errors.New("logger is required")
	}
	return &KeywordHandler{service: service, logger: logger}, nil
}

// List rejects unsupported sources/bodies and returns a validated keyword page.
func (h *KeywordHandler) List(c *gin.Context) {
	source := model.Source(c.Param("source"))
	if err := model.ValidateKeywordSource(source); err != nil {
		writeScraperError(c, h.logger, "list keywords failed", source, err)
		return
	}
	if c.Request.ContentLength != 0 || len(c.Request.TransferEncoding) > 0 {
		httpserver.WriteError(c, http.StatusBadRequest, httpserver.ErrorCodeMalformedRequest, "GET requests must not contain a body.", nil)
		return
	}
	query, err := dto.ParseKeywordQuery(c.Request.URL.RawQuery)
	if err != nil {
		writeScraperQueryError(c, err)
		return
	}
	page, err := h.service.ListKeywords(c.Request.Context(), source, query)
	if err != nil {
		writeScraperError(c, h.logger, "list keywords failed", source, err)
		return
	}
	items := make([]dto.KeywordResponse, 0, len(page.Items))
	for _, keyword := range page.Items {
		items = append(items, dto.NewKeywordResponse(keyword))
	}
	totalPages := page.TotalItems / query.PageSize
	if page.TotalItems%query.PageSize != 0 {
		totalPages++
	}
	httpserver.WritePage(c, http.StatusOK, items, httpserver.PageMeta{
		Number: query.PageNumber, Size: query.PageSize, TotalItems: page.TotalItems, TotalPages: totalPages,
	})
}

// Create accepts only mutable fields and returns the created keyword location.
func (h *KeywordHandler) Create(c *gin.Context) {
	h.writeKeyword(c, false)
}

// Replace updates a keyword identified by both the source and UUIDv7 path ID.
func (h *KeywordHandler) Replace(c *gin.Context) {
	h.writeKeyword(c, true)
}

// Archive moves a keyword into the archive, hiding it from the active list.
func (h *KeywordHandler) Archive(c *gin.Context) {
	source := model.Source(c.Param("source"))
	if err := model.ValidateKeywordSource(source); err != nil {
		writeScraperError(c, h.logger, "archive keyword failed", source, err)
		return
	}
	keyword, err := h.service.ArchiveKeyword(c.Request.Context(), source, c.Param("keyword_id"))
	if err != nil {
		writeScraperError(c, h.logger, "archive keyword failed", source, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, dto.NewKeywordResponse(keyword))
}

// Restore reactivates an archived keyword and resets its TTL from now.
func (h *KeywordHandler) Restore(c *gin.Context) {
	source := model.Source(c.Param("source"))
	if err := model.ValidateKeywordSource(source); err != nil {
		writeScraperError(c, h.logger, "restore keyword failed", source, err)
		return
	}
	keyword, err := h.service.RestoreKeyword(c.Request.Context(), source, c.Param("keyword_id"))
	if err != nil {
		writeScraperError(c, h.logger, "restore keyword failed", source, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, dto.NewKeywordResponse(keyword))
}

// Delete permanently removes a keyword and answers `{id, deleted: true}`.
func (h *KeywordHandler) Delete(c *gin.Context) {
	source := model.Source(c.Param("source"))
	if err := model.ValidateKeywordSource(source); err != nil {
		writeScraperError(c, h.logger, "delete keyword failed", source, err)
		return
	}
	keywordID := c.Param("keyword_id")
	if err := h.service.DeleteKeyword(c.Request.Context(), source, keywordID); err != nil {
		writeScraperError(c, h.logger, "delete keyword failed", source, err)
		return
	}
	h.logger.InfoContext(c.Request.Context(), "keyword deleted", "source", source, "keyword_id", keywordID)
	httpserver.WriteSuccess(c, http.StatusOK, dto.DeletedResponse{ID: keywordID, Deleted: true})
}

// writeKeyword shares strict decoding and error/response mapping for POST and PUT.
func (h *KeywordHandler) writeKeyword(c *gin.Context, replace bool) {
	source := model.Source(c.Param("source"))
	if err := model.ValidateKeywordSource(source); err != nil {
		writeScraperError(c, h.logger, "write keyword failed", source, err)
		return
	}
	var request dto.KeywordRequest
	if err := httpserver.DecodeJSONBody(c.Request, &request); err != nil {
		httpserver.WriteJSONDecodeError(c, err)
		return
	}
	replacement, err := request.DecodeReplacement()
	if err != nil {
		writeScraperError(c, h.logger, "decode keyword failed", source, err)
		return
	}
	var keyword model.ScraperKeyword
	if replace {
		keyword, err = h.service.ReplaceKeyword(c.Request.Context(), source, c.Param("keyword_id"), replacement)
	} else {
		keyword, err = h.service.CreateKeyword(c.Request.Context(), source, replacement)
	}
	if err != nil {
		writeScraperError(c, h.logger, "write keyword failed", source, err)
		return
	}
	status := http.StatusOK
	if !replace {
		status = http.StatusCreated
		c.Header("Location", "/api/v1/admin/scrapers/"+string(source)+"/keywords/"+keyword.ID)
	}
	httpserver.WriteSuccess(c, status, dto.NewKeywordResponse(keyword))
}
