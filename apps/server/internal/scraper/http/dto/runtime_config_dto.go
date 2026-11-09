package dto

import (
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"time"
)

// RuntimeConfigResponse exposes safe numeric/boolean startup defaults and observation time.
type RuntimeConfigResponse struct {
	Source     model.Source   `json:"source"`
	Defaults   map[string]any `json:"defaults"`
	ObservedAt string         `json:"observed_at"`
}

// NewRuntimeConfigResponse maps a read-only domain projection to the public wire shape.
func NewRuntimeConfigResponse(value model.RuntimeConfig) RuntimeConfigResponse {
	return RuntimeConfigResponse{Source: value.Source, Defaults: value.Defaults, ObservedAt: value.ObservedAt.Format(time.RFC3339Nano)}
}
