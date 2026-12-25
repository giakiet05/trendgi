package handler

import (
	"context"
	"errors"
	"log/slog"
	"net/http"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/gin-gonic/gin"
)

// QueueResumer lets a stopped source crawl again.
type QueueResumer interface {
	Resume(context.Context, model.Source) error
}

// QueueHandler serves admin actions on the crawl queue.
type QueueHandler struct {
	queue  QueueResumer
	logger *slog.Logger
}

// NewQueueHandler rejects missing dependencies before routing.
func NewQueueHandler(queue QueueResumer, logger *slog.Logger) (*QueueHandler, error) {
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
