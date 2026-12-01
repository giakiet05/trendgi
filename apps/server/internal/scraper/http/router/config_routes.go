// Package router registers scraper HTTP endpoints.
package router

import (
	"errors"

	scraperhandler "github.com/giakiet05/thesis/apps/server/internal/scraper/http/handler"
	"github.com/gin-gonic/gin"
)

// RegisterConfigRoutes attaches config endpoints beneath a source route group.
// Nil route groups or handlers return an error.
func RegisterConfigRoutes(sourceRoutes *gin.RouterGroup, configHandler *scraperhandler.ConfigHandler) error {
	if sourceRoutes == nil {
		return errors.New("source route group is required")
	}
	if configHandler == nil {
		return errors.New("config handler is required")
	}

	sourceRoutes.GET("/config", configHandler.GetConfig)
	sourceRoutes.PUT("/config", configHandler.ReplaceConfig)
	sourceRoutes.PUT("/schedule", configHandler.ReplaceSchedule)
	return nil
}
