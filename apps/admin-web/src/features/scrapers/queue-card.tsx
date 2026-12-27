import type { ReactNode } from 'react';
import { ListOrdered, Play } from 'lucide-react';
import { sourceNames, type QueueStatus, type QueueTargetCounts } from '../../data/contracts';
import { Button, ErrorBox, Facts, Notice, Time, type Tone } from '../../components/ui';
import { number } from '../../lib/format';
import { useT } from '../../lib/i18n';
import { explainCode } from '../runs/error-codes';

/** Translator returned by `useT`. */
type Translate = ReturnType<typeof useT>;

/** Dot colour of each queue state. */
export const queueTones: Record<QueueStatus['state'], Tone> = { OFF: 'neutral', STOPPED: 'red', PAUSED: 'amber', RUNNING: 'blue', WAITING: 'blue', IDLE: 'green' };

/** Reasons only the queue itself reports; scraper codes are explained by `explainCode`. */
const stopReasons: Record<string, string> = {
  BLOCKED_REPEATEDLY: 'The platform blocked several batches in a row.',
  SESSION_MISSING: 'The scraper has no saved sign-in session.',
  SESSION_EXPIRED: 'The saved sign-in session has expired.',
  ACCOUNT_RESTRICTED: 'The platform restricted the account.',
};

/**
 * One short line saying what the queue is doing with a source.
 *
 * @param t Translator.
 * @param queue Queue status of the source.
 * @returns Translated state text.
 */
export function queueLabel(t: Translate, queue: QueueStatus): string {
  switch (queue.state) {
    case 'OFF': return t('Queue off');
    case 'STOPPED': return t('Stopped, needs you');
    case 'PAUSED': return t('Resting after an error');
    case 'RUNNING': return t('Crawling now');
    case 'WAITING': return queue.waiting_for ? t('Waiting for {source}', { source: sourceNames[queue.waiting_for] }) : t('Starting shortly');
    case 'IDLE': return t(queue.next_batch_at ? 'Waiting for due targets' : 'No active targets');
  }
}

/** One counted line of the queue card: how many targets are due, crawled in the last day and failing. */
function CountRow({ label, counts }: { label: string; counts: QueueTargetCounts }) {
  const t = useT();
  return <tr><td><strong>{t(label)}</strong></td><td className="numeric">{number(counts.active)}</td><td className="numeric">{number(counts.due)}</td>
    <td className="numeric">{number(counts.crawled_last_day)}</td><td className="numeric">{number(counts.failing)}</td></tr>;
}

/**
 * Continuous crawling card of a source in the crawl queue (ADR-0057). It replaces the schedule card, whose
 * run times and interval the queue ignores: every target has its own due time and due targets run in small
 * batches.
 *
 * @param queue Queue status of the source.
 * @param enabled Stored on/off value of the schedule, which switches the queue for the source.
 * @param busy A save or resume is in flight; controls are disabled.
 * @param error Error of the last save or resume.
 * @param onToggle Saves the switch immediately.
 * @param onResume Lets a stopped source crawl again.
 * @param children Extra content under the counts, e.g. the scraper switch.
 */
export function QueueCard({ queue, enabled, busy, error, onToggle, onResume, children }: {
  queue: QueueStatus; enabled: boolean; busy: boolean; error: unknown; onToggle: (enabled: boolean) => void; onResume: () => void; children?: ReactNode;
}) {
  const t = useT(), reason = queue.stop_reason ? stopReasons[queue.stop_reason] ?? explainCode(queue.stop_reason) : null;
  return <section className={`panel schedule-card ${enabled ? 'on' : ''}`} aria-label={t('Continuous crawling')}>
    <div className="panel-heading">
      <div><h2 className="with-icon"><ListOrdered size={16}/>{t('Continuous crawling')}</h2>
        <p>{t('Every seed and keyword has its own due time. Due targets run in small batches, all day long.')}</p></div>
      <label className="switch"><input type="checkbox" role="switch" aria-label={t('Continuous crawling on')} checked={enabled} disabled={busy} onChange={event => onToggle(event.target.checked)}/><span aria-hidden="true"/>{t(enabled ? 'On' : 'Off')}</label>
    </div>
    <div className="schedule-summary">
      <div><span className={`health-dot ${queueTones[queue.state]}`} aria-hidden="true"/><Facts items={[<strong>{queueLabel(t, queue)}</strong>,
        queue.state === 'PAUSED' && <>{t('until')} <Time value={queue.paused_until}/></>,
        queue.state === 'IDLE' && queue.next_batch_at && <>{t('next batch')} <Time value={queue.next_batch_at}/></>]}/></div>
      {queue.target_delay_seconds != null && <div><span className="muted">{t('Rest between targets')}</span> {t('about {count} s, adjusted after each batch', { count: number(Math.round(queue.target_delay_seconds)) })}<small className="muted block">{t('The delay parameters below apply only to manual runs.')}</small></div>}
      {queue.search_budget && <div><span className="muted">{t('Keyword searches today')}</span> {t('{used} of {limit}', { used: number(queue.search_budget.used), limit: number(queue.search_budget.limit) })}<small className="muted block">{t('resets')} <Time value={queue.search_budget.reset_at}/></small></div>}
      {queue.keywords_paused_until && <div><span className="health-dot amber" aria-hidden="true"/>{t('Keywords rest because the platform blocked a search; seeds go on.')} {t('Until')} <Time value={queue.keywords_paused_until}/></div>}
    </div>
    {queue.state === 'STOPPED' && <Notice>
      <p>{reason ? t(reason) : queue.stop_reason} {t('Fix the cause first, then resume; the queue does not try again on its own.')}</p>
      <Button variant="secondary" busy={busy} onClick={onResume}><Play size={14}/>{t('Resume crawling')}</Button>
    </Notice>}
    <div className="table-wrap"><table className="queue-counts">
      <thead><tr><th>{t('Targets')}</th><th className="numeric">{t('Active')}</th><th className="numeric">{t('Due now')}</th><th className="numeric">{t('Crawled in 24 h')}</th><th className="numeric">{t('Failing')}</th></tr></thead>
      <tbody><CountRow label="Seeds" counts={queue.seeds}/><CountRow label="Keywords" counts={queue.keywords}/></tbody>
    </table></div>
    <ErrorBox error={error}/>
    {children}
  </section>;
}
