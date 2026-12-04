import { useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router';
import { usePreferences } from '../../app/context';
import { ApiError } from '../../data/client';
import { getClusterMap, type ClusterMapPoint, type RunClusterMap, type ClusterMapCluster, type MapProjection } from '../../data/cluster-map-api';
import { mapPosition, mapProjections } from './cluster-map-layout';
import { isActiveRun, type PipelineRun } from '../../data/contracts';
import { runSteps } from '../../data/demo-pipeline';
import { useT } from '../../lib/i18n';
import { Badge, ErrorBox, Panel } from '../../components/ui';
import './cluster-map.css';

/** Pan offset in CSS pixels and a bounded multiplier over the fixed display coordinates. */
type View = { zoom: number; x: number; y: number };
const initialView: View = { zoom: 1, x: 0, y: 0 };

/** Fetch a run's map lazily and distinguish legacy absence from operational errors. */
export function ClusterMapPanel({ runId, run }: { runId: string; run?: PipelineRun }) {
  const { mode } = usePreferences(), t = useT();
  const query = useQuery({ queryKey: ['pipeline', mode, 'cluster-map', runId], queryFn: ({ signal }) => getClusterMap(mode, runId, signal), refetchInterval: run && isActiveRun(run.status) ? 5000 : false });
  return <Panel title="Cluster Map">
    {query.isPending ? <p role="status">{t('Loading cluster map…')}</p>
      : query.error instanceof ApiError && query.error.code === 'CLUSTER_MAP_NOT_FOUND' ? <p className="muted">{t('No cluster map is available for this run.')}</p>
      : query.error ? <ErrorBox error={query.error} retry={() => { void query.refetch(); }}/>
      : query.data ? <ClusterMap key={runId} data={query.data} run={run}/> : null}
  </Panel>;
}

/** Draw one bounded map with fixed coordinates, cluster selection and accessible list controls. */
export function ClusterMap({ data, run }: { data: RunClusterMap; run?: PipelineRun }) {
  const t = useT(), { theme } = usePreferences();
  const canvas = useRef<HTMLCanvasElement>(null), container = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(720), [macro, setMacro] = useState(false);
  const [height, setHeight] = useState(460);
  const [outliers, setOutliers] = useState(true), [carved, setCarved] = useState(false);
  const [selection, setSelection] = useState<{ kind: 'macro' | 'final'; label: number } | null>(null);
  const [search, setSearch] = useState('');
  const [hover, setHover] = useState<ClusterMapPoint | null>(null);
  const [view, setView] = useState<View>(initialView);
  const [chosenProjection, setChosenProjection] = useState<MapProjection | null>(null);
  const projections = mapProjections(data);
  const projection = chosenProjection && projections.includes(chosenProjection) ? chosenProjection : projections[0] ?? 'pca_2d';
  const drag = useRef<{ x: number; y: number; moved: boolean; distance: number } | null>(null);
  const hasStages = data.clustering_method === 'valley_carve' && data.lineage_available && data.points.some(p => p.coarse_label !== undefined);
  /** Resolve the current stage label without changing coordinates or final metadata. */
  function labelOf(point: ClusterMapPoint): number { return macro ? point.coarse_label ?? -1 : point.label; }
  const children = selection?.kind === 'macro' ? data.clusters.filter(c => c.coarse_labels?.includes(selection.label)) : data.clusters.filter(c => c.label === selection?.label);
  const active = selection?.kind === 'macro' ? data.macro_clusters?.find(c => c.label === selection.label) : data.clusters.find(c => c.label === selection?.label);
  const selectedLabels = new Set(selection ? (macro ? selection.kind === 'macro' ? [selection.label] : children.flatMap(c => c.coarse_labels ?? []) : selection.kind === 'final' ? [selection.label] : children.map(c => c.label)) : []);
  const term = normalizeSearch(search.trim());
  const matchingFinal = useMemo(() => new Set(data.clusters.filter(cluster => !term || normalizeSearch([clusterTitle(cluster), ...cluster.keywords.map(k => k.term), String(cluster.label), ...data.points.filter(p => p.label === cluster.label).map(p => p.preview)].join(' ')).includes(term)).map(c => c.label)), [data, term]);
  const matchingMacro = new Set(data.clusters.filter(c => matchingFinal.has(c.label)).flatMap(c => c.coarse_labels ?? []));
  const points = data.points.filter(p => (outliers || labelOf(p) !== -1));
  const summaries = (macro ? data.macro_clusters ?? [] : data.clusters).filter(c => (outliers || c.label !== -1) && (!term || (macro ? matchingMacro : matchingFinal).has(c.label)));
  const clusterCount = summaries.filter(c => c.label >= 0).length;
  /** Format population counts with an explicit localized post unit. */
  function postCount(count: number): string { return t(count === 1 ? '{count} post' : '{count} posts', { count: count.toLocaleString() }); }
  /** Name a cluster ID explicitly, preserving the special outlier population. */
  function clusterLabel(label: number, isMacro = false): string { return label < 0 ? t('Outliers (-1)') : `${t(isMacro ? 'Macro cluster' : 'Cluster')} #${label}`; }
  /** Distinguish a macro identifier from its full post population. */
  function originLabel(label: number): string { const parent = data.macro_clusters?.find(c => c.label === label); return `${clusterLabel(label, true)} · ${parent ? postCount(parent.size) : t('Count unavailable')}`; }
  /** Select a stage-specific cluster while keeping its identity across view changes. */
  function selectLabel(label: number | null) { setSelection(label === null ? null : { kind: macro ? 'macro' : 'final', label }); setHover(null); }
  /** Show progress from the current run, falling back to the artifact's historical status. */
  function stepStatus(name: string, fallback?: string): string { return run ? runSteps(run).find(s => s.name === name)?.status ?? 'PENDING' : fallback ?? 'PENDING'; }
  /** Translate status codes as readable phase labels instead of exposing enum values. */
  function phaseLabel(status: string): string { return status === 'PENDING' ? t('Awaiting pipeline step') : t(status.charAt(0) + status.slice(1).toLowerCase().replaceAll('_', ' ')); }
  /** Fit the selected population without recomputing the projection. */
  function focusSelection() {
    const chosen = points.filter(p => selection?.kind === 'macro' ? p.coarse_label === selection.label : p.label === selection?.label);
    if (!chosen.length) return;
    const positions = chosen.map(point => mapPosition(point, projection));
    const xs = positions.map(p => p.x), ys = positions.map(p => p.y), minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
    const scale = Math.max(1, Math.min(width, height) / 2 - 28);
    const zoom = Math.min(12, Math.max(0.5, Math.min((width - 80) / (Math.max(0.05, maxX - minX) * scale), (height - 80) / (Math.max(0.05, maxY - minY) * scale))));
    setView({ zoom, x: -(minX + maxX) / 2 * scale * zoom, y: (minY + maxY) / 2 * scale * zoom });
  }
  /** Convert a point into CSS pixels under the current pan and zoom. */
  function screen(point: ClusterMapPoint): [number, number] {
    const scale = Math.max(1, Math.min(width, height) / 2 - 28) * view.zoom;
    const position = mapPosition(point, projection);
    return [width / 2 + position.x * scale + view.x, height / 2 - position.y * scale + view.y];
  }
  /** Locate the nearest visible point within a fixed pixel radius. */
  function hit(clientX: number, clientY: number): ClusterMapPoint | null {
    const rect = canvas.current!.getBoundingClientRect();
    const x = clientX - rect.left, y = clientY - rect.top;
    let nearest: ClusterMapPoint | null = null, distance = 81;
    for (const point of points) {
      if (term && !matchingFinal.has(point.label)) continue;
      const [px, py] = screen(point), d = (px - x) ** 2 + (py - y) ** 2;
      if (d < distance) { nearest = point; distance = d; }
    }
    return nearest;
  }
  useEffect(() => {
    const element = container.current;
    if (!element) return;
    const observer = new ResizeObserver(entries => {
      setWidth(Math.max(160, entries[0].contentRect.width));
      setHeight(Math.max(240, entries[0].contentRect.height));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    const element = canvas.current;
    if (!element) return;
    const ratio = window.devicePixelRatio || 1;
    element.width = width * ratio; element.height = height * ratio;
    const context = element.getContext('2d');
    if (!context) return;
    context.scale(ratio, ratio);
    context.clearRect(0, 0, width, height);
    for (const point of points) {
      const label = labelOf(point), [x, y] = screen(point);
      if (x < -8 || x > width + 8 || y < -8 || y > height + 8) continue;
      const emphasized = selectedLabels.has(label) || (carved && point.carved);
      context.globalAlpha = term && !matchingFinal.has(point.label) ? 0.06 : selection !== null && !selectedLabels.has(label) ? 0.12 : carved && !point.carved ? 0.2 : 0.85;
      context.fillStyle = label < 0 ? (theme === 'dark' ? '#9ca3af' : '#64748b') : `hsl(${(label * 137.508) % 360} 65% ${theme === 'dark' ? 67 : 40}%)`;
      context.beginPath(); context.arc(x, y, emphasized ? 4 : 2.6, 0, Math.PI * 2); context.fill();
      if (emphasized) { context.strokeStyle = theme === 'dark' ? '#fff' : '#111'; context.lineWidth = 0.7; context.stroke(); }
    }
    context.globalAlpha = 1;
  });
  useEffect(() => {
    const element = canvas.current;
    if (!element) return;
    /** Zoom about the mouse position and prevent the page from scrolling inside the map. */
    function wheel(event: WheelEvent) {
      event.preventDefault();
      const rect = element!.getBoundingClientRect(), x = event.clientX - rect.left - width / 2, y = event.clientY - rect.top - height / 2;
      setView(old => { const zoom = Math.min(12, Math.max(0.5, old.zoom * Math.exp(-event.deltaY * 0.001))); const factor = zoom / old.zoom;
        return { zoom, x: x - (x - old.x) * factor, y: y - (y - old.y) * factor }; });
    }
    element.addEventListener('wheel', wheel, { passive: false });
    return () => element.removeEventListener('wheel', wheel);
  }, [width, height]);
  /** Pan while dragging, otherwise update the document tooltip. */
  function move(event: ReactPointerEvent<HTMLCanvasElement>) {
    if (drag.current) {
      const dx = event.clientX - drag.current.x, dy = event.clientY - drag.current.y;
      drag.current.distance += Math.abs(dx) + Math.abs(dy);
      if (drag.current.distance > 3) drag.current.moved = true;
      drag.current.x = event.clientX; drag.current.y = event.clientY;
      setView(old => ({ ...old, x: old.x + dx, y: old.y + dy })); setHover(null);
    } else setHover(hit(event.clientX, event.clientY));
  }
  return <div className="cluster-map">
    <header className="cluster-map-overview">
      <div><p className="cluster-map-eyebrow">{t('Posts in this run')}</p><p className="cluster-map-population">{data.total_documents.toLocaleString()}<span>{t('posts')}</span></p></div>
      <div className="cluster-map-overview-note"><p>{t('{sampled} sampled of {total} posts', { sampled: data.sampled_documents, total: data.total_documents })}</p><p>{t('Topic names and trend states are shown as recorded for this run.')}</p></div>
      <details className="cluster-map-method"><summary>{t('About this map')}</summary><p>{t('Display projection only. Distances and density do not prove cluster quality.')} · {projection === 'umap_2d' ? 'UMAP' : 'PCA'}</p></details>
    </header>
    <div className="cluster-map-progress">
      {([['Matching', 'MATCH_TOPICS', data.matching_status], ['Topic analysis', 'ANALYZE_TOPICS', data.analysis_status], ['Trend evaluation', 'EVALUATE_TRENDS', data.trends_status]] as const).map(([label, name, fallback]) => <div key={name}><span>{t(label)}</span><strong>{phaseLabel(stepStatus(name, fallback))}</strong></div>)}
    </div>
    {stepStatus('ANALYZE_TOPICS', data.analysis_status) !== 'COMPLETED' && <p className="cluster-map-notice">{t('Topic analysis has not completed. Cluster keywords remain available.')}</p>}
    <div className="cluster-map-toolbar">
      <label className="cluster-map-projection"><span>{t('Projection')}</span><select aria-label={t('Projection')} value={projection} onChange={event => { setChosenProjection(event.target.value as MapProjection); setView(initialView); setHover(null); }}>
        <option value="umap_2d" disabled={!projections.includes('umap_2d')}>UMAP</option>
        <option value="pca_2d" disabled={!projections.includes('pca_2d')}>PCA</option>
      </select></label>
      {hasStages && <div className="cluster-map-stage" role="group" aria-label={t('Clustering stage')}>
        <button type="button" aria-pressed={macro} onClick={() => { setMacro(true); setHover(null); }}>{t('Stage 1 (Louvain Macro)')}</button>
        <button type="button" aria-pressed={!macro} onClick={() => { setMacro(false); setHover(null); }}>{t('Stage 2 (Final)')}</button>
      </div>}
    </div>
    {!projections.includes('umap_2d') && <p className="cluster-map-notice">{t('UMAP is unavailable for this map. Showing PCA.')}</p>}
    <div className="cluster-map-tools">
      <div className="cluster-map-filters"><label><input type="checkbox" checked={outliers} onChange={e => { setOutliers(e.target.checked); if (!e.target.checked && selection?.label === -1) setSelection(null); setHover(null); }}/><span>{t('Outliers (-1)')}</span></label>
      {hasStages && <button className="button secondary" aria-pressed={carved} onClick={() => setCarved(!carved)}>{t('Highlight carved')}</button>}</div>
      <div className="cluster-map-actions"><button className="button secondary" disabled={!selection} onClick={focusSelection}>{t('Focus selection')}</button>
      <button className="button secondary" onClick={() => { setView(initialView); setSelection(null); setHover(null); }}>{t('Reset view')}</button></div>
    </div>
    {!hasStages && data.clustering_method === 'valley_carve' && <p className="cluster-map-notice">{t('Macro lineage is unavailable for this historical run.')}</p>}
    <div className="cluster-map-layout">
      <aside className="cluster-map-directory" aria-label={t('Clusters')}>
        <header><h3>{t('Clusters')}</h3><span>{t(clusterCount === 1 ? '{count} cluster' : '{count} clusters', { count: clusterCount.toLocaleString() })}</span></header>
        <label className="cluster-map-search"><span>{t('Search clusters')}</span><input type="search" value={search} onChange={event => { setSearch(event.target.value); setHover(null); }} placeholder={t('Topic or keyword')}/></label>
        <div className="cluster-map-list" role="group" aria-label={t('Clusters')} tabIndex={0}>
          {summaries.map(cluster => <button type="button" key={cluster.label} title={!macro ? clusterTitle(cluster as ClusterMapCluster) : undefined} aria-pressed={selectedLabels.has(cluster.label)} onClick={() => selectLabel(cluster.label)}>
            {!macro && clusterTitle(cluster as ClusterMapCluster) ? <strong>{clusterTitle(cluster as ClusterMapCluster)}</strong> : null}{' '}
            <span>{clusterLabel(cluster.label, macro)} · {postCount(cluster.size)}</span>
          </button>)}
        </div>
        {term && !summaries.length && <p className="cluster-map-notice">{t('No clusters match this search.')}</p>}
      </aside>
      <div className="cluster-map-plot" role="region" aria-label={t('Cluster Map')}>
        <div ref={container} className="cluster-map-canvas">
        <canvas ref={canvas} style={{ width: '100%', height }} aria-label={t('Cluster map canvas')} onPointerDown={event => {
          if (event.button !== 0) return; event.currentTarget.setPointerCapture(event.pointerId); drag.current = { x: event.clientX, y: event.clientY, moved: false, distance: 0 };
        }} onPointerMove={move} onPointerUp={event => {
          if (drag.current && !drag.current.moved) { const point = hit(event.clientX, event.clientY); selectLabel(point ? labelOf(point) : null); }
          drag.current = null; event.currentTarget.releasePointerCapture(event.pointerId);
        }} onPointerCancel={() => { drag.current = null; }} onPointerLeave={() => setHover(null)}/>

        {hover && <div role="tooltip" className="cluster-map-tooltip"><strong>{hover.preview}</strong><p>{hover.source} · {t('Cluster')} #{labelOf(hover)}</p><p>{data.clusters.find(c => c.label === hover.label)?.topics?.map(topic => topic.topic_name).join(', ')}</p></div>}
        </div>
        <p className="cluster-map-hint">{t('Scroll to zoom. Drag to pan. Select a point or a cluster from the sidebar.')}</p>
      </div>
      <aside className="cluster-map-details" aria-label={t('Selected cluster')} aria-live="polite">
        <div className="cluster-map-detail-head"><span className="cluster-map-eyebrow">{t('Selected cluster')}</span><h3>{selection === null ? t('Select a cluster') : selection.kind === 'macro' ? clusterLabel(selection.label, true) : clusterTitle(children[0]) || clusterLabel(selection.label)}</h3></div>
        {active && <div className="cluster-map-counts"><div><strong>{active.size.toLocaleString()}</strong><span>{t('posts')}</span></div><div><strong>{active.sampled_size}</strong><span>{t('Sampled posts')}</span></div></div>}
        {active && <section className="cluster-map-detail-section"><h4>{t('Source distribution')}</h4><dl className="cluster-map-sources">{Object.entries(active.sources ?? {}).map(([source, count]) => <div key={source}><dt>{source}</dt><dd>{postCount(count)}</dd></div>)}</dl></section>}
        {selection?.kind === 'final' && children[0]?.coarse_labels?.length ? <section className="cluster-map-detail-section"><h4>{t('Macro origins')}</h4><p>{children[0].coarse_labels.map(originLabel).join(', ')}</p></section> : null}
        {children.map(cluster => <section className="cluster-map-detail-section" key={cluster.label}>
          {selection?.kind === 'macro' && <h4>{clusterTitle(cluster) || clusterLabel(cluster.label)} · {postCount(cluster.size)}</h4>}
          <h4>{t('Cluster keywords')}</h4><ul className="cluster-map-keywords">{cluster.keywords?.map(k => <li key={k.term}>{k.term}</li>)}</ul>
          {cluster.topics?.map(topic => <div className="cluster-map-topic" key={topic.topic_id}>
            <span className="cluster-map-eyebrow">{t('Topic details')}</span>
            <Link className="text-link" to={`/admin/topics/${topic.topic_id}`}>{topic.topic_name || topic.topic_id}</Link>
            <p className="cluster-map-topic-count">{postCount(topic.size)}</p>
            <div className="cluster-map-badges">{topic.coherence && <Badge value={topic.coherence}/>} {topic.scope && <Badge value={topic.scope}/>}</div>
            {topic.trend_id && <div className="cluster-map-trend"><Link className="text-link" to={`/admin/trends/${topic.trend_id}`}>{t('Trend')}</Link><Badge value={topic.trend_state ?? ''}/></div>}
            <p className="cluster-map-provenance">{t(topic.name_source === 'analysis' ? 'Analysis recorded by run' : 'No analysis history; showing cluster keywords')}{topic.analysis_run_id && <code>{topic.analysis_run_id.slice(-8)}</code>}</p>
          </div>)}
        </section>)}
        {!selection && <p className="cluster-map-empty-hint">{t('Choose a point on the map or a cluster from the list to inspect its details.')}</p>}
      </aside>
    </div>
    {!data.points.length && <p>{t('No documents to display.')}</p>}
  </div>;
}

/** Normalize Vietnamese searches without requiring exact accents or capitalization. */
function normalizeSearch(value: string): string { return value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/gi, 'd').toLocaleLowerCase('vi'); }

/** Prefer run-scoped topic names, falling back to the cluster's own keywords. */
function clusterTitle(cluster?: ClusterMapCluster): string { return cluster?.topics?.map(topic => topic.topic_name).filter(Boolean).join(' / ') || cluster?.keywords?.slice(0, 3).map(keyword => keyword.term).join(', ') || ''; }
