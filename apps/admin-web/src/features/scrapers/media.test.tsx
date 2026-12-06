import { render, screen } from '@testing-library/react';
import { beforeEach, expect, it } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router';
import { AppProviders, queryClient } from '../../app/context';
import { demoSnapshot, resetDemo, updateDemo } from '../../data/demo-store';
import { RunDetailPage } from './runs';

/** Restore a deterministic run without backend or source traffic. */
beforeEach(() => {
  queryClient.clear();
  localStorage.clear();
  localStorage.setItem('thesis.dashboard.mode', 'demo');
  resetDemo();
});

/** Render the real run detail route with isolated demo metadata. */
function mountRun() {
  const id = demoSnapshot().runs[0].id;
  return render(<AppProviders><MemoryRouter initialEntries={['/admin/scrapers/runs/' + id]}><Routes><Route path="/admin/scrapers/runs/:id" element={<RunDetailPage/>}/></Routes></MemoryRouter></AppProviders>);
}

it('shows reported image reference counters independently of published items', async () => {
  updateDemo(state => {
    Object.assign(state.runs[0].counts, {media_discovered: 27, media_stored: 25, media_failed: 2, media_bytes_stored: 4096, items_media_incomplete: 1});
  });
  mountRun();
  expect(await screen.findByText('Image archival')).toBeInTheDocument();
  expect(screen.getByText('Images stored')).toBeInTheDocument();
  expect(screen.getByText('27')).toBeInTheDocument();
  expect(screen.getByText('25')).toBeInTheDocument();
  expect(screen.queryByText('Image archival was not reported for this run.')).not.toBeInTheDocument();
});

it('keeps unreported legacy image counts unknown', async () => {
  mountRun();
  expect(await screen.findByText('Image archival was not reported for this run.')).toBeInTheDocument();
});
