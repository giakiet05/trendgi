import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders, queryClient } from '../../app/context';
import { demoPipelineRuns } from '../../data/demo-pipeline';
import { RunView } from './pages';
import { setLocale } from '../../lib/i18n';

vi.mock('./ClusterMapPanel', () => ({ ClusterMapPanel: () => <div>Run-level map</div> }));
vi.mock('../runs/run-log', () => ({ useRunLog: () => ({}), LogViewer: () => <div>Step log</div> }));

/** Expose the actual router search string to check shareable visualization links. */
function Location() { return <output>{useLocation().search}</output>; }

beforeEach(() => { queryClient.clear(); setLocale('en'); });

it('opens a run-level visualization from the clustering step and preserves it across reload URLs', () => {
 const run = demoPipelineRuns(hours => new Date(Date.now() - hours * 3600_000).toISOString()).find(r => r.kind === 'INGEST')!;
 run.status = 'COMPLETED';
 run.stages.forEach(stage => stage.steps.forEach(step => { step.status = 'COMPLETED'; }));
 render(<AppProviders><MemoryRouter initialEntries={['/?step=CLUSTER_DOCUMENTS']}><RunView run={run}/><Location/></MemoryRouter></AppProviders>);
 expect(screen.queryByText('Run-level map')).not.toBeInTheDocument();
 const openMap = screen.getByRole('link', { name: 'Open visualization' });
 expect(openMap.closest('header')).toBe(screen.getByRole('heading', { name: /Cluster documents/ }).closest('header'));
 fireEvent.click(openMap);
 expect(screen.getByRole('tab', { name: 'Visualization' })).toHaveAttribute('aria-selected', 'true');
 expect(screen.getByRole('tabpanel', { name: 'Visualization' })).toHaveTextContent('Run-level map');
 expect(screen.getByText('?step=CLUSTER_DOCUMENTS&view=visualization')).toBeInTheDocument();
 expect(within(screen.getByRole('tablist', { name: 'Run views' })).getAllByRole('tab')).toHaveLength(2);
 fireEvent.click(screen.getByRole('tab', { name: 'Pipeline run' }));
 expect(screen.getByRole('navigation', { name: 'Run steps' })).toBeVisible();
 expect(screen.getByRole('button', { name: 'Summary' })).toBeVisible();
 expect(screen.getByRole('button', { name: 'Full run log' })).toBeVisible();
 expect(screen.getByRole('heading', { name: /Cluster documents/ })).toBeVisible();
 expect(screen.queryByText('Run-level map')).not.toBeInTheDocument();
});

it('keeps the visualization journey visible before clustering has completed', () => {
 const run = demoPipelineRuns(hours => new Date(Date.now() - hours * 3600_000).toISOString()).find(r => r.kind === 'INGEST')!;
 run.stages.forEach(stage => stage.steps.forEach(step => { if (step.name === 'CLUSTER_DOCUMENTS') step.status = 'PENDING'; }));
 render(<AppProviders><MemoryRouter initialEntries={['/?view=visualization']}><RunView run={run}/></MemoryRouter></AppProviders>);
 expect(screen.getByRole('tab', { name: 'Visualization' })).toHaveAttribute('aria-selected', 'true');
 expect(screen.getByText('The map becomes available after clustering completes.')).toBeInTheDocument();
});


it('retains the complete original pipeline sidebar on the summary screen', () => {
 const run = demoPipelineRuns(hours => new Date(Date.now() - hours * 3600_000).toISOString()).find(r => r.kind === 'INGEST')!;
 render(<AppProviders><MemoryRouter><RunView run={run}/></MemoryRouter></AppProviders>);
 expect(within(screen.getByRole('tablist', { name: 'Run views' })).getAllByRole('tab')).toHaveLength(2);
 expect(screen.getByRole('button', { name: 'Summary' })).toBeVisible();
 expect(screen.getByRole('button', { name: 'Full run log' })).toBeVisible();
 expect(screen.getByRole('navigation', { name: 'Run steps' })).toBeVisible();
 expect(screen.getByRole('heading', { name: 'Pipeline' })).toBeVisible();
});
