import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AppProviders, queryClient } from '../../app/context';
import { ApiError } from '../../data/client';
import { getClusterMap, type RunClusterMap } from '../../data/cluster-map-api';
import { ClusterMapPanel } from './ClusterMapPanel';
import { setLocale } from '../../lib/i18n';

vi.mock('../../data/cluster-map-api', () => ({ getClusterMap: vi.fn() }));
const data: RunClusterMap = {
 matching_status: 'COMPLETED', analysis_status: 'COMPLETED', trends_status: 'COMPLETED', metadata_basis: 'run',
 run_id: 'run', clustering_method: 'valley_carve', projection: 'pca_2d', total_documents: 2, sampled_documents: 2, lineage_available: true,
 clusters: [{ label: 0, size: 2, sampled_size: 2, carved: true, coarse_labels: [3], sources: { news: 2 }, keywords: [{ term: 'ECCO', weight: 1 }], topics: [{ topic_id: 'topic', topic_name: 'ECCO factory', size: 2, trend_id: 'trend', trend_state: 'RISING' }] }],
 macro_clusters: [{ label: 3, size: 2, sampled_size: 2, sources: { news: 2 } }],
 points: [{ document_id: 'd1', x: 0, y: 0, label: 0, coarse_label: 3, carved: true, source: 'news', preview: 'ECCO closure' }],
};

/** Render the real query panel under the same preferences/router used by the application. */
function mount() { return render(<AppProviders><MemoryRouter><ClusterMapPanel runId="run"/></MemoryRouter></AppProviders>); }

describe('ClusterMapPanel', () => {
 beforeEach(() => {
   queryClient.clear(); setLocale('en'); localStorage.setItem('thesis.dashboard.mode', 'hybrid');
   vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} });
   vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null);
 });
 it('shows loading then a quiet legacy empty state', async () => {
   vi.mocked(getClusterMap).mockRejectedValue(new ApiError('CLUSTER_MAP_NOT_FOUND', 'missing', [], undefined, 404));
   mount(); expect(screen.getByRole('status')).toHaveTextContent('Loading cluster map');
   expect(await screen.findByText('No cluster map is available for this run.')).toBeInTheDocument();
   expect(screen.queryByRole('alert')).not.toBeInTheDocument();
 });
 it('switches stages without moving points, selects clusters and links real topics/trends', async () => {
   vi.mocked(getClusterMap).mockResolvedValue(data); mount();
   const final = await screen.findByRole('button', { name: 'Stage 2 (Final)' });
   expect(final).toHaveAttribute('aria-pressed', 'true');
   fireEvent.click(screen.getByRole('button', { name: /Cluster #0 · 2 posts/ }));
   expect(screen.getByRole('link', { name: 'ECCO factory' })).toHaveAttribute('href', '/admin/topics/topic');
   expect(screen.getByRole('link', { name: /Trend/ })).toHaveAttribute('href', '/admin/trends/trend');
   fireEvent.click(screen.getByRole('button', { name: 'Stage 1 (Louvain Macro)' }));
   expect(screen.getByRole('button', { name: 'Macro cluster #3 · 2 posts' })).toHaveAttribute('aria-pressed', 'true');
   fireEvent.click(final);
   expect(screen.getByRole('button', { name: /Cluster #0 · 2 posts/ })).toHaveAttribute('aria-pressed', 'true');
   fireEvent.click(screen.getByRole('button', { name: 'Stage 1 (Louvain Macro)' }));
   fireEvent.click(screen.getByRole('button', { name: 'Macro cluster #3 · 2 posts' }));
   expect(screen.getByRole('heading', { name: 'Macro cluster #3' })).toBeInTheDocument();
   fireEvent.click(screen.getByRole('button', { name: 'Highlight carved' }));
   expect(screen.getByRole('button', { name: 'Highlight carved' })).toHaveAttribute('aria-pressed', 'true');
   fireEvent.click(screen.getByRole('button', { name: 'Reset view' }));
   expect(screen.getByRole('heading', { name: 'Select a cluster' })).toBeInTheDocument();
 });
 it('searches topic names, cluster keywords and sampled document text without accents', async () => {
   vi.mocked(getClusterMap).mockResolvedValue({ ...data, clusters: [...data.clusters, { ...data.clusters[0], label: 1, keywords: [{ term: 'lao động', weight: 1 }], topics: [{ topic_id: 'other', topic_name: 'Nhà máy đóng cửa', size: 2 }] }] });
   mount(); await screen.findByRole('searchbox');
   fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'nha may' } });
   expect(screen.getByRole('button', { name: /Cluster #1 · 2 posts/ })).toBeInTheDocument();
   expect(screen.queryByRole('button', { name: /Cluster #0 · 2 posts/ })).not.toBeInTheDocument();
   fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'lao dong' } });
   expect(screen.getByRole('button', { name: /Cluster #1 · 2 posts/ })).toBeInTheDocument();
   fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'closure' } });
   expect(screen.getByRole('button', { name: /Cluster #0 · 2 posts/ })).toBeInTheDocument();
   fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'unmatched' } });
   expect(screen.getByText('No clusters match this search.')).toBeInTheDocument();
 });
 it('retains a merged final cluster across all of its macro origins', async () => {
   vi.mocked(getClusterMap).mockResolvedValue({ ...data, clusters: [{ ...data.clusters[0], coarse_labels: [3, 4] }], macro_clusters: [...data.macro_clusters!, { label: 4, size: 1, sampled_size: 1, sources: { news: 1 } }] });
   mount(); fireEvent.click(await screen.findByRole('button', { name: /Cluster #0 · 2 posts/ }));
   fireEvent.click(screen.getByRole('button', { name: 'Stage 1 (Louvain Macro)' }));
   expect(screen.getByRole('button', { name: 'Macro cluster #3 · 2 posts' })).toHaveAttribute('aria-pressed', 'true');
   expect(screen.getByRole('button', { name: 'Macro cluster #4 · 1 post' })).toHaveAttribute('aria-pressed', 'true');
   expect(screen.getByRole('heading', { name: 'ECCO factory' })).toBeInTheDocument();
   fireEvent.click(screen.getByRole('button', { name: 'Stage 2 (Final)' }));
   expect(screen.getByRole('button', { name: /Cluster #0 · 2 posts/ })).toHaveAttribute('aria-pressed', 'true');
 });
 it('explains incomplete topic analysis while leaving clustering output usable', async () => {
   vi.mocked(getClusterMap).mockResolvedValue({ ...data, analysis_status: 'RUNNING', trends_status: 'PENDING', clusters: [{ ...data.clusters[0], topics: [] }] });
   mount();
   expect(await screen.findByText('Topic analysis has not completed. Cluster keywords remain available.')).toBeInTheDocument();
   expect(screen.getByRole('button', { name: /ECCO Cluster #0/ })).toBeInTheDocument();
   expect(screen.getByText('Awaiting pipeline step')).toBeInTheDocument();
 });
 it('labels cluster IDs and post counts explicitly in English and Vietnamese', async () => {
   vi.mocked(getClusterMap).mockResolvedValue(data); mount();
   fireEvent.click(await screen.findByRole('button', { name: /Cluster #0 · 2 posts/ }));
   expect(screen.getByText('Macro cluster #3 · 2 posts')).toBeInTheDocument();
   expect(screen.getAllByText('2 posts').length).toBeGreaterThan(0);
   setLocale('vi');
   expect(await screen.findByRole('button', { name: /Cụm #0 · 2 bài/ })).toBeInTheDocument();
   expect(screen.getByText('Cụm Macro #3 · 2 bài')).toBeInTheDocument();
   expect(screen.getAllByText('2 bài').length).toBeGreaterThan(0);
 });
 it('names the outlier population explicitly and excludes it from the cluster count', async () => {
   vi.mocked(getClusterMap).mockResolvedValue({ ...data, clusters: [...data.clusters, { label: -1, size: 3, sampled_size: 1, carved: false, keywords: [], sources: { news: 3 }, topics: [] }] });
   mount();
   expect(await screen.findByRole('button', { name: 'Outliers (-1) · 3 posts' })).toBeInTheDocument();
   expect(screen.getByText('1 cluster')).toBeInTheDocument();
 });
 it('supports Vietnamese and hides macro switching when lineage is absent', async () => {
   setLocale('vi'); vi.mocked(getClusterMap).mockResolvedValue({ ...data, lineage_available: false }); mount();
   expect(await screen.findByText('Lượt chạy cũ này chưa có thông tin cụm Macro gốc.')).toBeInTheDocument();
   expect(screen.queryByRole('group', { name: 'Tầng gom cụm' })).not.toBeInTheDocument();
   setLocale('en');
 });
});
