package service

import (
	"context"
	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// GetClusterMap returns a stored map for a canonical run ID, propagating storage errors.
func (s *Service) GetClusterMap(ctx context.Context, id string) (model.ClusterMap, error) {
	if !isCanonicalUUID(id, 0) {
		return model.ClusterMap{}, model.ErrInvalidID
	}
	return s.docs.GetClusterMap(ctx, id)
}
