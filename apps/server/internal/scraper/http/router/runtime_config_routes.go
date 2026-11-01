package router

import (
	"errors"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/http/handler"
	"github.com/gin-gonic/gin"
)

// RegisterRuntimeConfigRoutes attaches the read-only endpoint to one source group.
func RegisterRuntimeConfigRoutes(group *gin.RouterGroup, h *handler.RuntimeConfigHandler) error {
	if group == nil || h == nil {
		return errors.New("runtime config group and handler are required")
	}
	group.GET("/runtime-config", h.GetRuntimeConfig)
	return nil
}
