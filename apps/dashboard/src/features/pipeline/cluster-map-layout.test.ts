import { describe, expect, it } from 'vitest';
import type { RunClusterMap } from '../../data/cluster-map-api';
import { mapPosition, mapProjections } from './cluster-map-layout';

const point = { document_id: 'd', x: 0.1, y: 0.2, label: 7, carved: false, source: 'news', preview: 'post' };
const map = { projection: 'pca_2d', points: [point] } as RunClusterMap;

describe('map projection coordinates', () => {
  it('keeps legacy positions usable without inventing an alternate layout', () => {
    expect(mapProjections(map)).toEqual(['pca_2d']);
    expect(mapPosition(point, 'pca_2d')).toBe(point);
  });
  it('prefers complete UMAP layouts without changing point identity or labels', () => {
    const updated = { ...map, projections: ['pca_2d', 'umap_2d'] as const, points: [{ ...point, positions: { umap_2d: { x: -0.8, y: 0.7 } } }] };
    expect(mapProjections({ ...updated, projections: [...updated.projections] })).toEqual(['umap_2d', 'pca_2d']);
    expect(mapPosition(updated.points[0], 'umap_2d')).toEqual({ x: -0.8, y: 0.7 });
    expect(updated.points[0].label).toBe(7);
  });
  it('rejects partial and nonfinite alternate layouts instead of mixing coordinate frames', () => {
    const positions = { umap_2d: { x: 0.5, y: 0.4 } };
    expect(mapProjections({ ...map, projections: ['umap_2d'], points: [{ ...point, positions }, point] })).toEqual(['pca_2d']);
    expect(mapProjections({ ...map, projections: ['umap_2d'], points: [{ ...point, positions: { umap_2d: { x: NaN, y: 0 } } }] })).toEqual(['pca_2d']);
  });
});
