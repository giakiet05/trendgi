package router

import (
	"errors"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/http/handler"
	"github.com/gin-gonic/gin"
)

// RegisterRunRoutes attaches cross-source history and source-scoped dispatch.
func RegisterRunRoutes(scrapers *gin.RouterGroup, h *handler.RunHandler) error {
	if scrapers == nil || h == nil {
		return errors.New("scraper route group and run handler are required")
	}
	scrapers.GET("/runs", h.List)
	scrapers.GET("/runs/daily", h.ListDays)
	scrapers.GET("/runs/:run_id", h.Get)
	for _, action := range []string{"pause", "resume", "cancel"} {
		scrapers.POST("/runs/:run_id/"+action, func(c *gin.Context) {
			c.Params = append(c.Params, gin.Param{Key: "action", Value: action})
			h.Control(c)
		})
	}
	scrapers.POST("/:source/runs", h.Create)
	scrapers.POST("/:source/runs/seeds", h.CreateSeeds)
	scrapers.POST("/:source/runs/keywords", h.CreateKeywords)
	return nil
}
