package service

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// RuntimeConfigClient fetches the safe startup projection from a fixed scraper.
type RuntimeConfigClient interface {
	RuntimeDefaults(context.Context, model.Source) (map[string]float64, error)
}

// RuntimeConfigService reads actual environment-backed defaults without storing them.
type RuntimeConfigService struct{ client RuntimeConfigClient }

// NewRuntimeConfigService requires a private scraper client and performs no I/O.
func NewRuntimeConfigService(client RuntimeConfigClient) (*RuntimeConfigService, error) {
	if client == nil {
		return nil, errors.New("runtime config client is required")
	}
	return &RuntimeConfigService{client: client}, nil
}

// GetRuntimeConfig returns observed startup defaults, not settings of an active run.
// Invalid sources and dependency failures preserve their domain error identity.
func (s *RuntimeConfigService) GetRuntimeConfig(ctx context.Context, source model.Source) (model.RuntimeConfig, error) {
	if !source.IsValid() {
		return model.RuntimeConfig{}, model.ErrScraperNotFound
	}
	defaults, err := s.client.RuntimeDefaults(ctx, source)
	if err != nil {
		return model.RuntimeConfig{}, fmt.Errorf("read scraper runtime defaults: %w", err)
	}
	return model.RuntimeConfig{Source: source, Defaults: defaults, ObservedAt: time.Now().UTC()}, nil
}
