package router

import (
	"errors"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/http/handler"
	"github.com/gin-gonic/gin"
)

// RegisterQueueRoutes attaches crawl queue actions beneath a source route group.
func RegisterQueueRoutes(sourceRoutes *gin.RouterGroup, h *handler.QueueHandler) error {
	if sourceRoutes == nil || h == nil {
		return errors.New("source route group and queue handler are required")
	}
	sourceRoutes.POST("/queue/resume", h.Resume)
	sourceRoutes.GET("/queue/settings", h.GetSettings)
	sourceRoutes.PUT("/queue/settings", h.SaveSettings)
	return nil
}
