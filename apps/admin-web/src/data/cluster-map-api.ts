import { ApiError, request } from './client';
import type { DataMode } from './contracts';

/** Supported display layouts; neither changes stored cluster memberships. */
export type MapProjection = 'umap_2d' | 'pca_2d';
/** Coordinates of one frozen document in a named layout. */
export interface MapPosition { x: number; y: number }

/** A sampled document; macro lineage is absent on unreplayed historical maps. */
export interface ClusterMapPoint {
  document_id: string; x: number; y: number; label: number; coarse_label?: number;
  carved: boolean; source: string; preview: string;
  positions?: Partial<Record<MapProjection, MapPosition>>;
}
/** Matching can split one cluster among several topics. */
export interface ClusterMapTopic {
  name_source?: string; analysis_run_id?: string; coherence?: string; scope?: string;
  topic_id: string; topic_name: string; size: number; trend_id?: string; trend_state?: string;
}
/** Full-population cluster metadata with explicit sampled counts. */
export interface ClusterMapCluster {
  label: number; size: number; sampled_size: number; coarse_labels?: number[]; carved: boolean;
  keywords: { term: string; weight: number }[]; sources: Record<string, number>; topics: ClusterMapTopic[];
}
/** Display artifact of a single run. Coordinates stay fixed when switching stages. */
export interface RunClusterMap {
  metadata_basis?: string; evaluated_at?: string; matching_status?: string; analysis_status?: string; trends_status?: string;
  run_id: string; clustering_method: string; projection: string; total_documents: number;
  projections?: MapProjection[];
  sampled_documents: number; lineage_available: boolean; clusters: ClusterMapCluster[];
  macro_clusters?: { label: number; size: number; sampled_size: number; sources: Record<string, number> }[];
  points: ClusterMapPoint[];
}

/** Fetch real run data; demo mode has no fabricated cluster artifact. */
export async function getClusterMap(mode: DataMode, runId: string, signal?: AbortSignal): Promise<RunClusterMap> {
  if (mode === 'demo') throw new ApiError('CLUSTER_MAP_NOT_FOUND', 'No cluster map is available for this run.', [], undefined, 404);
  return (await request<RunClusterMap>(`/api/v1/admin/pipeline/runs/${encodeURIComponent(runId)}/cluster-map`, { signal })).data;
}
