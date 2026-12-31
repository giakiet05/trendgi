import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Send } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { useAuth } from '../../data/auth-api';
import { pipelineApi } from '../../data/pipeline-api';
import type { NotificationSendReport } from '../../data/notify-api';
import type { PipelineRun, PipelineStep } from '../../data/contracts';
import { Badge, Button, ErrorBox, Notice, Panel, Stat } from '../../components/ui';
import { number } from '../../lib/format';
import { useT } from '../../lib/i18n';

const WARNING_LABELS: Record<string, string> = {
  TOPICS_INCOMPLETE: 'Topics hit max output tokens (incomplete)',
  TOPICS_FAILED: 'Topics failed during analysis',
  POST_PICKS_FAILED: 'Post picking failed for some topics',
  REVIEWS_FAILED: 'Topic reviews failed',
  FACET_CALLS_FAILED: 'Facet calls failed',
  UNEXPECTED_REASONING_TOKENS: 'Reasoning tokens returned while effort=none',
  HIGH_MEMORY_USAGE: 'Peak RAM exceeded warning threshold',
};

/** Format milliseconds into a concise human-readable duration string. */
function formatDuration(ms: number): string {
  if (!ms || ms <= 0) return '0s';
  const totalSec = Math.floor(ms / 1000);
  if (totalSec < 60) return `${totalSec}s`;
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  if (mins < 60) return `${mins}m ${secs}s`;
  return `${Math.floor(mins / 60)}h ${mins % 60}m`;
}

/** Collect the highest recorded peak_rss_mb for each step across its attempts. */
function stepPeakMemory(run: PipelineRun): { step: PipelineStep; peakMB: number }[] {
  const rows: { step: PipelineStep; peakMB: number }[] = [];
  for (const stage of run.stages) {
    for (const step of stage.steps) {
      let peak: number | null = null;
      for (const att of step.attempts) {
        if (typeof att.peak_rss_mb === 'number' && (peak === null || att.peak_rss_mb > peak)) {
          peak = att.peak_rss_mb;
        }
      }
      if (peak !== null) rows.push({ step, peakMB: peak });
    }
  }
  return rows;
}

/**
 * Pipeline Run Report tab: summarizes run health verdict, LLM token/failure counters,
 * per-step peak memory against the configured container limit, and manual Telegram/email resend.
 */
export function RunReportPanel({ run, stepLabel }: { run: PipelineRun; stepLabel: (name: string) => string }) {
  const t = useT();
  const { mode } = usePreferences();
  const { isAdmin } = useAuth();
  const [sendReport, setSendReport] = useState<NotificationSendReport | null>(null);
  const notify = useMutation({
    mutationFn: () => pipelineApi(mode).notify(run.id),
    onSuccess: result => setSendReport(result),
  });

  const report = run.report;
  if (!report) {
    return <Notice>{t('Report data is not available for this run yet.')}</Notice>;
  }

  const verdictBadge = report.verdict === 'OK' ? 'COMPLETED' : report.verdict === 'WARNING' ? 'DEGRADED' : 'FAILED';
  const verdictText = report.verdict === 'OK' ? t('OK') : report.verdict === 'WARNING' ? t('Completed with warnings') : t('Failed');
  const peakRows = stepPeakMemory(run);
  const limitMB = report.memory_limit_mb || 3072;
  const threshold = report.memory_threshold_percent || 85;
  const peakPct = report.peak_rss_mb != null ? (report.peak_rss_mb / limitMB) * 100 : null;
  const totalIssues = report.topics_incomplete + report.topics_failed + report.post_picks_failed + report.reviews_failed + report.facet_calls_failed;

  return <div className="space-y-4">
    <Panel
      title="Run report"
      description="Unified health summary across execution, LLM quality, topic outcomes and peak memory."
      action={isAdmin && mode !== 'demo' && (
        <Button variant="secondary" busy={notify.isPending} onClick={() => { setSendReport(null); notify.mutate(); }}>
          <Send size={15}/>{t('Send to Telegram')}
        </Button>
      )}
    >
      <div className="detail-pair">
        <span>{t('Verdict')}</span>
        <div className="badge-row">
          <Badge value={verdictBadge}>{verdictText}</Badge>
          <span className="muted">{t('Raw status')}: <code>{run.status}</code></span>
        </div>
      </div>
      {report.error_code && (
        <Notice>{report.error_code}{report.error_message ? `: ${report.error_message}` : ''}</Notice>
      )}
      {report.warnings.length > 0 && (
        <div className="stack-list">
          {report.warnings.map((code, index) => (
            <div
              key={code}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: '0.75rem',
                flexWrap: 'wrap',
                padding: '0.625rem 0',
                borderBottom: index < report.warnings.length - 1 ? '1px solid var(--border-subtle, var(--border))' : undefined,
              }}
            >
              <Badge value="DEGRADED">{code}</Badge>
              <span>{t(WARNING_LABELS[code] ?? code)}</span>
            </div>
          ))}
        </div>
      )}
      <ErrorBox error={notify.error}/>
      {sendReport && (
        <Notice success={sendReport.results.some(r => r.status === 'sent')}>
          {sendReport.results.map(r => `${r.channel}: ${r.status}${r.error ? ` (${r.error})` : ''}`).join(' · ')}
        </Notice>
      )}
    </Panel>

    <div className="stats-grid" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(10.5rem, 1fr))' }}>
      <Stat label="Duration" value={formatDuration(report.duration_ms)}/>
      <Stat label="Topics analyzed" value={number(report.topics_analyzed)}/>
      <Stat label="Issues" value={number(totalIssues)}/>
      <Stat label="LLM tokens" value={number(report.llm_input_tokens + report.llm_output_tokens)}/>
      <Stat label="Peak RAM" value={report.peak_rss_mb != null ? `${number(report.peak_rss_mb)} MiB` : '—'}/>
    </div>

    <Panel title="LLM health & topic analysis" description="Surfaced even when the run completes so silent LLM failures are never missed.">
      <div className="form-grid">
        <div className="detail-pair"><span>{t('Topics analyzed')}</span><strong>{number(report.topics_analyzed)}</strong></div>
        <div className="detail-pair"><span>{t('Topics reused')}</span><strong>{number(report.topics_reused)}</strong></div>
        <div className="detail-pair"><span>{t('Topics incomplete')}</span><strong>{number(report.topics_incomplete)}</strong></div>
        <div className="detail-pair"><span>{t('Topics failed')}</span><strong>{number(report.topics_failed)}</strong></div>
        <div className="detail-pair"><span>{t('Post picks failed')}</span><strong>{number(report.post_picks_failed)}</strong></div>
        <div className="detail-pair"><span>{t('Reviews failed')}</span><strong>{number(report.reviews_failed)}</strong></div>
        <div className="detail-pair"><span>{t('Facet calls failed')}</span><strong>{number(report.facet_calls_failed)}</strong></div>
        <div className="detail-pair"><span>{t('Unexpected reasoning calls')}</span><strong>{number(report.llm_unexpected_reasoning_calls)}</strong></div>
        <div className="detail-pair"><span>{t('Input tokens')}</span><strong>{number(report.llm_input_tokens)}</strong></div>
        <div className="detail-pair"><span>{t('Output tokens')}</span><strong>{number(report.llm_output_tokens)}</strong></div>
        <div className="detail-pair"><span>{t('Cache hits')}</span><strong>{number(report.llm_cache_hits)}</strong></div>
        <div className="detail-pair"><span>{t('Reasoning effort')}</span><code>{report.topic_effort || 'default'} / {report.facet_effort || 'default'}</code></div>
      </div>
    </Panel>

    <Panel
      title="Peak memory by step (peak_rss_mb)"
      description={peakPct != null
        ? t('Peak {peak} MiB / {limit} MiB ({pct}%), warning threshold {threshold}%.', { peak: number(report.peak_rss_mb!), limit: number(limitMB), pct: peakPct.toFixed(1), threshold: String(threshold) })
        : 'Peak RAM readings will appear for runs executed after v0.9.35.'}
    >
      {peakRows.length === 0 ? (
        <p className="muted">{t('No peak_rss_mb readings recorded on this run.')}</p>
      ) : (
        <div className="stack-list">
          {peakRows.map(({ step, peakMB }, index) => {
            const pct = Math.min(100, (peakMB / limitMB) * 100);
            const over = pct >= threshold;
            const thresholdLeft = Math.min(100, Math.max(0, threshold));
            return <div
              key={step.name}
              style={{
                display: 'grid',
                gridTemplateColumns: 'minmax(11rem, 14rem) minmax(0, 1fr) minmax(9rem, auto)',
                gap: '0.75rem',
                alignItems: 'center',
                padding: '0.5rem 0',
                borderBottom: index < peakRows.length - 1 ? '1px solid var(--border-subtle, var(--border))' : undefined,
                fontSize: '0.8125rem',
              }}
            >
              <span style={{ color: 'var(--text)', fontWeight: 500, overflowWrap: 'anywhere' }}>{t(stepLabel(step.name))}</span>
              <div style={{ width: '100%', height: '0.75rem', borderRadius: '999px', background: 'var(--bg)', border: '1px solid var(--border)', overflow: 'hidden', position: 'relative' }}>
                <div style={{ width: `${pct}%`, height: '100%', background: over ? 'var(--danger, #dc2626)' : 'var(--primary)' }}/>
                <span
                  aria-hidden="true"
                  title={`${threshold}% threshold`}
                  style={{ position: 'absolute', top: 0, bottom: 0, left: `${thresholdLeft}%`, width: '2px', background: 'var(--tone-amber-fg, #d97706)' }}
                />
              </div>
              <span className="numeric" style={{ textAlign: 'right', whiteSpace: 'nowrap', fontWeight: over ? 600 : 400, color: over ? 'var(--danger, #dc2626)' : 'var(--text)' }}>{number(peakMB)} MiB ({pct.toFixed(1)}%)</span>
            </div>;
          })}
        </div>
      )}
    </Panel>

    <Panel title="Run input & output" description="Aggregate counters recorded across steps.">
      <div className="form-grid">
        <div className="detail-pair"><span>{t('Kafka records sealed')}</span><strong>{number(report.records_sealed)}</strong></div>
        <div className="detail-pair"><span>{t('New topics')}</span><strong>{number(report.topics_created)}</strong></div>
        <div className="detail-pair"><span>{t('Facets created')}</span><strong>{number(report.facets_created)}</strong></div>
        <div className="detail-pair"><span>{t('Facet summaries')}</span><strong>{number(report.facet_summaries_written)}</strong></div>
        <div className="detail-pair"><span>{t('Trends opened')}</span><strong>{number(report.trends_opened)}</strong></div>
        <div className="detail-pair"><span>{t('Trends updated')}</span><strong>{number(report.trends_updated)}</strong></div>
      </div>
    </Panel>
  </div>;
}
