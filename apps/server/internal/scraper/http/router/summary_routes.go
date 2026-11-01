package router

import (
	"errors"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/http/handler"
	"github.com/gin-gonic/gin"
)

// RegisterSummaryRoutes mounts the module root without a trailing-slash redirect.
func RegisterSummaryRoutes(group *gin.RouterGroup, h *handler.SummaryHandler) error {
	if group == nil || h == nil {
		return errors.New("summary route group and handler are required")
	}
	group.GET("", h.List)
	return nil
}
