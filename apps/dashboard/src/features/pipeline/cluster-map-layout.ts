import type { ClusterMapPoint, MapPosition, MapProjection, RunClusterMap } from '../../data/cluster-map-api';

/**
 * List complete layouts, preferring UMAP, while retaining legacy single-layout maps.
 * @param data Frozen map artifact with optional additional coordinates.
 * @returns Only layouts available for every point; partial coordinate systems are never mixed.
 */
export function mapProjections(data: RunClusterMap): MapProjection[] {
  return (['umap_2d', 'pca_2d'] as const).filter(name => {
    if (name === data.projection) return true;
    return Boolean(data.projections?.includes(name)) && data.points.every(point => {
      const value = point.positions?.[name];
      return value !== undefined && Number.isFinite(value.x) && Number.isFinite(value.y);
    });
  });
}

/**
 * Resolve the position of a document without changing its identity or cluster label.
 * @param point Stored sampled document.
 * @param projection Selected complete layout.
 * @returns Its selected coordinates, or its original coordinates for a legacy map.
 */
export function mapPosition(point: ClusterMapPoint, projection: MapProjection): MapPosition {
  return point.positions?.[projection] ?? point;
}
