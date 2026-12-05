package router

import (
	"errors"

	scraperhandler "github.com/giakiet05/thesis/apps/server/internal/scraper/http/handler"
	"github.com/gin-gonic/gin"
)

// RegisterSeedChannelRoutes attaches seed endpoints beneath a source route group.
// Nil route groups or handlers return an error before routes are registered.
func RegisterSeedChannelRoutes(sourceRoutes *gin.RouterGroup, handler *scraperhandler.SeedChannelHandler) error {
	if sourceRoutes == nil {
		return errors.New("source route group is required")
	}
	if handler == nil {
		return errors.New("seed channel handler is required")
	}
	seeds := sourceRoutes.Group("/seed-channels")
	seeds.GET("", handler.List)
	seeds.POST("", handler.Create)
	seeds.PUT("/:seed_channel_id", handler.Replace)
	seeds.DELETE("/:seed_channel_id", handler.Delete)
	return nil
}
