package router

import (
	"errors"

	scraperhandler "github.com/giakiet05/thesis/apps/server/internal/scraper/http/handler"
	"github.com/gin-gonic/gin"
)

// RegisterKeywordRoutes attaches keyword endpoints beneath a source route group.
// Nil groups or handlers fail before registering any route.
func RegisterKeywordRoutes(sourceRoutes *gin.RouterGroup, handler *scraperhandler.KeywordHandler) error {
	if sourceRoutes == nil {
		return errors.New("source route group is required")
	}
	if handler == nil {
		return errors.New("keyword handler is required")
	}
	keywords := sourceRoutes.Group("/keywords")
	keywords.GET("", handler.List)
	keywords.POST("", handler.Create)
	keywords.PUT("/:keyword_id", handler.Replace)
	keywords.POST("/:keyword_id/archive", handler.Archive)
	keywords.POST("/:keyword_id/restore", handler.Restore)
	keywords.DELETE("/:keyword_id", handler.Delete)
	return nil
}
