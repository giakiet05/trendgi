import { describe, expect, it } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { AppProviders } from '../../app/context';
import { RunReportPanel } from './report';
import type { PipelineRun } from '../../data/contracts';

const sampleRun: PipelineRun = {
  id: '01a2c8f7-e672-7c97-9efd-7fc7a2a18bdf',
  command_id: 'cmd-1',
  kind: 'INGEST',
  trigger: 'SCHEDULED',
  status: 'COMPLETED',
  criteria: null,
  sealed: null,
  preprocessing_version: 'v1',
  stages: [
    {
      name: 'PROCESSING',
      steps: [
        {
          name: 'CLUSTER_DOCUMENTS',
          status: 'COMPLETED',
          attempts: [
            {
              number: 1,
              job_id: 'job-1',
              status: 'COMPLETED',
              accepted_at: null,
              started_at: null,
              finished_at: null,
              progress: null,
              counts: null,
              peak_rss_mb: 2680,
              error: null,
            },
          ],
        },
      ],
    },
  ],
  control_revision: 0,
  control_action: '',
  control_requested_at: null,
  error: null,
  requested_at: '2026-12-30T22:00:00Z',
  started_at: '2026-12-30T22:00:19Z',
  finished_at: '2026-12-30T22:14:42Z',
  worked_ms: 863000,
  working_since: null,
  report: {
    verdict: 'WARNING',
    warnings: ['TOPICS_INCOMPLETE', 'UNEXPECTED_REASONING_TOKENS', 'HIGH_MEMORY_USAGE'],
    duration_ms: 863000,
    peak_rss_mb: 2680,
    peak_rss_step: 'CLUSTER_DOCUMENTS',
    memory_limit_mb: 3072,
    memory_threshold_percent: 85,
    records_sealed: 12000,
    topics_created: 1,
    topics_analyzed: 5,
    topics_reused: 43,
    topics_incomplete: 26,
    topics_failed: 0,
    post_picks_failed: 0,
    reviews_failed: 0,
    facet_calls_failed: 0,
    facets_created: 0,
    facet_summaries_written: 40,
    trends_opened: 0,
    trends_updated: 10,
    llm_input_tokens: 1234154,
    llm_output_tokens: 520530,
    llm_cache_hits: 0,
    llm_unexpected_reasoning_calls: 12,
    topic_effort: 'none',
    facet_effort: 'none',
  },
};

describe('RunReportPanel', () => {
  it('renders warning verdict, LLM counters and peak RSS bars', () => {
    render(
      <AppProviders>
        <RunReportPanel run={sampleRun} stepLabel={name => name} />
      </AppProviders>,
    );
    expect(screen.getByText('Completed with warnings')).toBeInTheDocument();
    expect(screen.getByText('TOPICS_INCOMPLETE')).toBeInTheDocument();
    expect(screen.getByText('UNEXPECTED_REASONING_TOKENS')).toBeInTheDocument();
    expect(screen.getAllByText(/2,680 MiB/).length).toBeGreaterThanOrEqual(2);
    const incompleteRow = screen.getByText('Topics incomplete').closest('.detail-pair') as HTMLElement;
    expect(within(incompleteRow).getByText('26')).toBeInTheDocument();
    const reasoningRow = screen.getByText('Unexpected reasoning calls').closest('.detail-pair') as HTMLElement;
    expect(within(reasoningRow).getByText('12')).toBeInTheDocument();
  });
});
