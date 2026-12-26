import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AppProviders, queryClient } from '../../app/context';
import { ApiError } from '../../data/client';
import { getClusterMap, type RunClusterMap } from '../../data/cluster-map-api';
import { ClusterMapPanel } from './ClusterMapPanel';
import { setLocale } from '../../lib/i18n';

vi.mock('../../data/cluster-map-api', () => ({ getClusterMap: vi.fn() }));
const data: RunClusterMap = {
 matching_status: 'COMPLETED', analysis_status: 'COMPLETED', trends_status: 'COMPLETED', run_id: 'run', projection: 'pca_2d', total_documents: 2, sampled_documents: 2,
 clusters: [{ label: 0, size: 2, sampled_size: 2, sources: { news: 2 }, topic_name: 'ECCO factory', trend_id: 'trend', trend_state: 'RISING',
   decision: { action: 'JOINED', topic_id: 'topic', reason: null, one_story: 0.93, advertising: 0.02, compared: [{ topic_id: 'topic', topic_name: 'ECCO factory', similarity: 0.981, cluster_share: 0.8, topic_share: 0.4, same: 0.97 }] } }],
 points: [{ document_id: 'd1', x: 0, y: 0, label: 0, source: 'news', preview: 'ECCO closure' }],
};
const dropped = { label: 1, size: 5, sampled_size: 2, sources: { tiktok: 5 }, decision: { action: 'DROPPED' as const, topic_id: null, reason: 'NOT_ONE_STORY', one_story: 0.12, advertising: 0.05, compared: null } };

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
 it('defaults to UMAP and switches locally while preserving cluster selection', async () => {
   vi.mocked(getClusterMap).mockClear();
   vi.mocked(getClusterMap).mockResolvedValue({ ...data, projections: ['pca_2d', 'umap_2d'], points: data.points.map(point => ({ ...point, positions: { pca_2d: { x: point.x, y: point.y }, umap_2d: { x: 0.8, y: -0.6 } } })) });
   mount();
   const select = await screen.findByRole('combobox', { name: 'Projection' });
   expect(select).toHaveValue('umap_2d');
   fireEvent.click(screen.getByRole('button', { name: /Cluster #0 · 2 posts/ }));
   fireEvent.change(select, { target: { value: 'pca_2d' } });
   expect(select).toHaveValue('pca_2d');
   expect(screen.getByRole('heading', { name: 'ECCO factory' })).toBeInTheDocument();
   fireEvent.change(select, { target: { value: 'umap_2d' } });
   expect(screen.getByRole('button', { name: /Cluster #0 · 2 posts/ })).toHaveAttribute('aria-pressed', 'true');
   expect(getClusterMap).toHaveBeenCalledTimes(1);
   setLocale('vi');
   expect(await screen.findByRole('combobox', { name: 'Phép chiếu' })).toHaveValue('umap_2d');
 });
 it('uses PCA honestly for legacy maps with no UMAP coordinates', async () => {
   vi.mocked(getClusterMap).mockResolvedValue(data); mount();
   expect(await screen.findByRole('combobox', { name: 'Projection' })).toHaveValue('pca_2d');
   expect(screen.getByRole('option', { name: 'UMAP' })).toBeDisabled();
   expect(screen.getByText('UMAP is unavailable for this map. Showing PCA.')).toBeInTheDocument();
 });
 it('searches and selects from the cluster sidebar while preserving map and topic context', async () => {
   vi.mocked(getClusterMap).mockClear();
   vi.mocked(getClusterMap).mockResolvedValue(data); mount();
   const directory = await screen.findByRole('complementary', { name: 'Clusters' });
   expect(screen.getByRole('region', { name: 'Cluster Map' })).toContainElement(screen.getByLabelText('Cluster map canvas'));
   fireEvent.change(within(directory).getByRole('searchbox'), { target: { value: 'ECCO' } });
   fireEvent.click(within(directory).getByRole('button', { name: /Cluster #0 · 2 posts/ }));
   const details = screen.getByRole('complementary', { name: 'Selected cluster' });
   expect(within(details).getAllByRole('link', { name: 'ECCO factory' })[0]).toHaveAttribute('href', '/admin/topics/topic');
   fireEvent.change(within(directory).getByRole('searchbox'), { target: { value: '' } });
   expect(within(directory).getByRole('button', { name: /Cluster #0 · 2 posts/ })).toHaveAttribute('aria-pressed', 'true');
   expect(within(details).getByRole('heading', { name: 'ECCO factory' })).toBeInTheDocument();
   expect(getClusterMap).toHaveBeenCalledTimes(1);
 });
 it('shows why a cluster joined its topic, with links to the topic and its trend', async () => {
   vi.mocked(getClusterMap).mockResolvedValue(data); mount();
   fireEvent.click(await screen.findByRole('button', { name: /Cluster #0 · 2 posts · Joined a topic/ }));
   const details = screen.getByRole('complementary', { name: 'Selected cluster' });
   expect(within(details).getAllByRole('link', { name: 'ECCO factory' })[0]).toHaveAttribute('href', '/admin/topics/topic');
   expect(within(details).getByRole('link', { name: /Rising/ })).toHaveAttribute('href', '/admin/trends/trend');
   expect(details).toHaveTextContent('One story (LLM)93%');
   expect(details).toHaveTextContent('similarity 0.98 · shared posts: 80% of the cluster, 40% of the topic · same story (LLM) 97%');
   fireEvent.click(screen.getByRole('button', { name: 'Reset view' }));
   expect(screen.getByRole('heading', { name: 'Select a cluster' })).toBeInTheDocument();
 });
 it('explains a dropped cluster and hides LLM figures when the LLM was off', async () => {
   vi.mocked(getClusterMap).mockResolvedValue({ ...data, clusters: [dropped, { ...data.clusters[0], decision: { ...data.clusters[0].decision!, one_story: null, advertising: null, compared: [{ ...data.clusters[0].decision!.compared![0], same: null }] } }] }); mount();
   fireEvent.click(await screen.findByRole('button', { name: /Cluster #1 · 5 posts · Dropped/ }));
   expect(screen.getByText('The LLM found more than one story in it.')).toBeInTheDocument();
   expect(screen.getByRole('heading', { name: 'Cluster #1' })).toBeInTheDocument();
   fireEvent.click(screen.getByRole('button', { name: /Cluster #0/ }));
   expect(screen.queryByText(/\(LLM\)/)).not.toBeInTheDocument();
 });
 it('searches topic names and sampled document text without accents', async () => {
   vi.mocked(getClusterMap).mockResolvedValue({ ...data, clusters: [...data.clusters, { ...data.clusters[0], label: 1, topic_name: 'Nhà máy đóng cửa' }] });
   mount(); await screen.findByRole('searchbox');
   fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'nha may' } });
   expect(screen.getByRole('button', { name: /Cluster #1 · 2 posts/ })).toBeInTheDocument();
   expect(screen.queryByRole('button', { name: /Cluster #0 · 2 posts/ })).not.toBeInTheDocument();
   fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'closure' } });
   expect(screen.getByRole('button', { name: /Cluster #0 · 2 posts/ })).toBeInTheDocument();
   fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'unmatched' } });
   expect(screen.getByText('No clusters match this search.')).toBeInTheDocument();
 });
 it('explains incomplete matching while leaving clustering output usable', async () => {
   vi.mocked(getClusterMap).mockResolvedValue({ ...data, matching_status: 'RUNNING', analysis_status: 'PENDING', trends_status: 'PENDING', clusters: [{ label: 0, size: 2, sampled_size: 2, sources: { news: 2 }, decision: null }] });
   mount();
   expect(await screen.findByText('Clusters show what was decided about them once matching completes.')).toBeInTheDocument();
   expect(screen.getByRole('button', { name: /Cluster #0 · 2 posts/ })).toBeInTheDocument();
   expect(screen.getAllByText('Awaiting pipeline step').length).toBeGreaterThan(0);
 });
 it('labels cluster IDs and post counts explicitly in English and Vietnamese', async () => {
   vi.mocked(getClusterMap).mockResolvedValue(data); mount();
   expect(await screen.findByRole('button', { name: /Cluster #0 · 2 posts/ })).toBeInTheDocument();
   setLocale('vi');
   expect(await screen.findByRole('button', { name: /Cụm #0 · 2 bài · Nối vào chủ đề/ })).toBeInTheDocument();
   setLocale('en');
 });
 it('names the outlier population explicitly and excludes it from the cluster count', async () => {
   vi.mocked(getClusterMap).mockResolvedValue({ ...data, clusters: [...data.clusters, { label: -1, size: 3, sampled_size: 1, sources: { news: 3 }, decision: null }] });
   mount();
   expect(await screen.findByRole('button', { name: 'Outliers (-1) · 3 posts' })).toBeInTheDocument();
   expect(screen.getByText('1 cluster')).toBeInTheDocument();
 });
});
