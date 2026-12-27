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

// QueueControl resumes a stopped source and reads or changes the numbers its queue works with.
type QueueControl interface {
	Resume(context.Context, model.Source) error
	GetSettings(context.Context, model.Source) (model.QueueSettingsView, error)
	SaveSettings(ctx context.Context, source model.Source, expectedRevision int64, values map[string]float64) (model.QueueSettingsView, error)
}

// QueueHandler serves admin actions on the crawl queue.
type QueueHandler struct {
	queue  QueueControl
	logger *slog.Logger
}

// NewQueueHandler rejects missing dependencies before routing.
func NewQueueHandler(queue QueueControl, logger *slog.Logger) (*QueueHandler, error) {
	if queue == nil || logger == nil {
		return nil, errors.New("crawl queue and logger are required")
	}
	return &QueueHandler{queue: queue, logger: logger}, nil
}

// Resume clears the stop of one source; it answers 200, or a validation error when the queue does not crawl the source.
func (h *QueueHandler) Resume(c *gin.Context) {
	if !emptyRunBody(c) {
		return
	}
	source := model.Source(c.Param("source"))
	if err := h.queue.Resume(c.Request.Context(), source); err != nil {
		writeScraperError(c, h.logger, "resume crawl queue source failed", source, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, gin.H{"source": source, "resumed": true})
}

// GetSettings returns every queue setting of one source with its default, limits and value in use.
func (h *QueueHandler) GetSettings(c *gin.Context) {
	source := model.Source(c.Param("source"))
	view, err := h.queue.GetSettings(c.Request.Context(), source)
	if err != nil {
		writeScraperError(c, h.logger, "read crawl queue settings failed", source, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, dto.NewQueueSettingsResponse(view))
}

// SaveSettings replaces the values an admin changed; settings left out return to their defaults.
func (h *QueueHandler) SaveSettings(c *gin.Context) {
	source := model.Source(c.Param("source"))
	var request dto.SaveQueueSettingsRequest
	if err := httpserver.DecodeJSONBody(c.Request, &request); err != nil {
		httpserver.WriteJSONDecodeError(c, err)
		return
	}
	revision, values, err := request.Decode()
	if err != nil {
		writeScraperError(c, h.logger, "decode crawl queue settings failed", source, err)
		return
	}
	view, err := h.queue.SaveSettings(c.Request.Context(), source, revision, values)
	if err != nil {
		writeScraperError(c, h.logger, "save crawl queue settings failed", source, err)
		return
	}
	httpserver.WriteSuccess(c, http.StatusOK, dto.NewQueueSettingsResponse(view))
}
