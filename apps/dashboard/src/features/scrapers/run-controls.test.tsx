import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router';
import { AppProviders, queryClient } from '../../app/context';
import { demoSnapshot, resetDemo, updateDemo } from '../../data/demo-store';
import { scraperApi } from '../../data/scraper-api';
import { RunControls } from './run-controls';
import type { RunStatus } from '../../data/contracts';

/** Prepare a fixed execution without enabling demo's automatic lifecycle ticker. */
function mount(status: RunStatus) {
  const run = {...demoSnapshot().runs[0], status, control_revision:0};
  updateDemo(state => {state.runs = [run];});
  render(<AppProviders><MemoryRouter><RunControls run={run}/></MemoryRouter></AppProviders>);
  return run;
}

beforeEach(() => { queryClient.clear(); localStorage.clear(); localStorage.setItem('thesis.dashboard.mode','demo'); resetDemo(); vi.restoreAllMocks(); });

describe('execution controls', () => {
  it.each(['QUEUED','PAUSE_REQUESTED','RESUME_REQUESTED'] as const)('allows cancel but no early resume in %s', status => {
    mount(status);
    expect(screen.getByRole('button',{name:'Cancel run'})).toBeEnabled();
    expect(screen.queryByRole('button',{name:'Resume run'})).not.toBeInTheDocument();
  });
  it('submits a revision-checked pause and stores only the returned snapshot', async () => {
    const user = userEvent.setup(), run = mount('RUNNING'), api = scraperApi('demo');
    const control = vi.spyOn(api,'control');
    await user.click(screen.getByRole('button',{name:'Pause run'}));
    await waitFor(() => expect(control).toHaveBeenCalledWith(run.id,'pause',0));
    await waitFor(() => expect(queryClient.getQueryData(['scraper','demo','run',run.id])).toMatchObject({status:'PAUSED',control_revision:1}));
  });
  it('requires confirmation before cancellation and preserves published counts', async () => {
    const user = userEvent.setup(), run = mount('PAUSED'), api = scraperApi('demo');
    const control = vi.spyOn(api,'control');
    expect(screen.getByText(/keeps its browser context/)).toBeVisible();
    await user.click(screen.getByRole('button',{name:'Cancel run'}));
    expect(control).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button',{name:'Confirm cancellation'}));
    await waitFor(() => expect(control).toHaveBeenCalledWith(run.id,'cancel',0));
    expect(demoSnapshot().runs[0].counts).toEqual(run.counts);
  });
  it('resumes a paused existing run even when its source is disabled', async () => {
    const user = userEvent.setup(), run = mount('PAUSED');
    updateDemo(state => {state.configs.filter(cfg=>cfg.source===run.source).forEach(cfg=>{cfg.is_enabled=false;});});
    await user.click(screen.getByRole('button',{name:'Resume run'}));
    await waitFor(() => expect(demoSnapshot().runs[0].status).toBe('RUNNING'));
  });
  it('does not offer controls after completion', () => {
    mount('COMPLETED');
    expect(screen.queryByRole('button',{name:'Pause run'})).not.toBeInTheDocument();
    expect(screen.queryByRole('button',{name:'Cancel run'})).not.toBeInTheDocument();
  });
  it('rejects stale control intent without mutating the run', async () => {
    const run = mount('RUNNING'), api = scraperApi('demo');
    await api.control(run.id,'pause',0);
    await expect(api.control(run.id,'resume',0)).rejects.toMatchObject({code:'SCRAPER_CONTROL_CONFLICT'});
    expect(demoSnapshot().runs[0].status).toBe('PAUSED');
  });
});
