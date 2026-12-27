import { ApiError, request } from './client';
import type { DataMode } from './contracts';

/** Supported display layouts; neither changes stored cluster memberships. */
export type MapProjection = 'umap_2d' | 'pca_2d';
/** Coordinates of one frozen document in a named layout. */
export interface MapPosition { x: number; y: number }

/** A sampled document and its cluster (-1 for outliers). */
export interface ClusterMapPoint { document_id: string; x: number; y: number; label: number; source: string; preview: string; positions?: Partial<Record<MapProjection, MapPosition>> }
/** One known topic a cluster was compared with; shares are of common posts, `same` is the LLM probability or null. */
export interface ClusterCompared { topic_id: string; topic_name: string; similarity: number; cluster_share: number; topic_share: number; same: number | null }
/** What MATCH_TOPICS decided about a cluster; `one_story` and `advertising` are LLM probabilities, null without the LLM. */
export interface ClusterDecision { action: 'CREATED' | 'JOINED' | 'DROPPED' | 'SKIPPED'; topic_id: string | null; reason: string | null; one_story: number | null; advertising: number | null; compared: ClusterCompared[] | null }
/** Full-population cluster metadata with explicit sampled counts; topic and trend are those of the decision. */
export interface ClusterMapCluster { label: number; size: number; sampled_size: number; sources: Record<string, number>; decision: ClusterDecision | null; topic_name?: string; trend_id?: string; trend_state?: string }
/** Display artifact of a single run. */
export interface RunClusterMap {
  run_id: string; evaluated_at?: string | null; matching_status?: string; analysis_status?: string; trends_status?: string; projection: string; projections?: MapProjection[];
  total_documents: number; sampled_documents: number; clusters: ClusterMapCluster[]; points: ClusterMapPoint[];
}

/** Fetch real run data; demo mode has no fabricated cluster artifact. */
export async function getClusterMap(mode: DataMode, runId: string, signal?: AbortSignal): Promise<RunClusterMap> {
  if (mode === 'demo') throw new ApiError('CLUSTER_MAP_NOT_FOUND', 'No cluster map is available for this run.', [], undefined, 404);
  return (await request<RunClusterMap>(`/api/v1/admin/pipeline/runs/${encodeURIComponent(runId)}/cluster-map`, { signal })).data;
}
