package scraperhttp

import (
	"errors"

	"github.com/gin-gonic/gin"
)

// RegisterRoutes attaches scraper configuration endpoints to an API route group.
// Nil route groups or handlers return an error.
func RegisterRoutes(api *gin.RouterGroup, configHandler *ConfigHandler) error {
	if api == nil {
		return errors.New("API route group is required")
	}
	if configHandler == nil {
		return errors.New("config handler is required")
	}

	scrapers := api.Group("/scrapers/:source")
	scrapers.GET("/config", configHandler.GetConfig)
	scrapers.PUT("/config", configHandler.ReplaceConfig)
	return nil
}
