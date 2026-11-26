import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import { MemoryRouter } from 'react-router';
import { AppProviders, queryClient } from '../../app/context';
import type { KafkaBacklog } from '../../data/contracts';
import { backlogSummary, KafkaInputPage } from './kafka';
import { PipelinePage } from './pages';

const backlog = (pending: number, expired = 0, available = true): KafkaBacklog => ({ available, pending, expired, partitions: [] });

beforeEach(() => {
  queryClient.clear();
  localStorage.clear();
  localStorage.setItem('thesis.dashboard.mode', 'demo');
});

describe('backlog summary line', () => {
  it('counts waiting events with the right plural', () => {
    expect(backlogSummary(backlog(1))).toBe('1 event waiting in Kafka');
    expect(backlogSummary(backlog(0))).toBe('0 events waiting in Kafka');
  });

  it('mentions expired events and an unreadable backlog', () => {
    expect(backlogSummary(backlog(3, 2))).toBe('3 events waiting in Kafka · 2 expired before ingest');
    expect(backlogSummary(backlog(0, 0, false))).toBe('Kafka backlog unavailable');
  });
});

describe('Kafka input page (plan v0.7, P1)', () => {
  it('holds the data flow, the backlog and the read point', async () => {
    render(<AppProviders><MemoryRouter><KafkaInputPage/></MemoryRouter></AppProviders>);
    expect(await screen.findByRole('heading', { name: 'Kafka backlog' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Kafka read point' })).toBeInTheDocument();
    expect(screen.getByRole('list', { name: /Stored data/ })).toBeInTheDocument();
  });

  it('leaves only a backlog line with a link on the Runs page', async () => {
    render(<AppProviders><MemoryRouter><PipelinePage/></MemoryRouter></AppProviders>);
    expect(await screen.findByText(/events? waiting in Kafka/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Kafka input/ })).toHaveAttribute('href', '/admin/processing/kafka');
    expect(screen.queryByRole('heading', { name: 'Kafka backlog' })).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Kafka read point' })).not.toBeInTheDocument();
  });
});
