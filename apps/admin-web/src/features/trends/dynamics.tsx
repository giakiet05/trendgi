import { ActivityBars, TimelineChart } from '../../components/charts';
import { Badge, Empty, Panel } from '../../components/ui';
import { sourceNames, type Topic, type Trend, type TrendDynamics } from '../../data/contracts';
import { date, number } from '../../lib/format';
import { useT } from '../../lib/i18n';

/** Plain meaning of lifecycle reasons stored on trend observations (ADR-0019 and v0.4 round 3). */
const reasonText: Record<string, string> = {
  TREND_CREATED: 'Opened: the topic crossed the detection threshold.',
  TREND_DETECTED: 'Detection threshold crossed.',
  TREND_CONFIRMED: 'Confirmed: activity held strong after opening.',
  SUSTAINED_EVENT: 'Opened: sustained high-volume event across many channels.',
  BELOW_END_LEVEL_CONFIRMING: 'Below end threshold; waiting for confirmation before ending.',
  BACK_TO_PRE_TREND_LEVEL: 'Ended: 24h share stayed below the end threshold.',
  REVIVED: 'Detected again after ending: continues as a new wave.',
  MANUAL_HIDDEN: 'Dismissed because a user hid the topic.',
  SCOPE_GENERAL: 'Ended: the topic was re-analyzed as a general subject, which never trends.',
  WAITING_FOR_DATA: 'Not enough data in this window yet.',
};

/** Phase colors used for the lifecycle phase strip under the share chart. */
const phaseColors: Record<string, string> = {
  PRE_TREND: '#cbd5e1',
  CANDIDATE: '#3b82f6',
  RISING: '#16a34a',
  STABLE: '#ea580c',
  PEAKED: '#ea580c',
  FALLING: '#94a3b8',
  ENDED: '#64748b',
  DISMISSED: '#cbd5e1',
};

/** Percent text of a 0–1 share, or a dash. */
function percent(value: number | null | undefined, digits = 0): string { return value === null || value === undefined ? '—' : `${(value * 100).toFixed(digits)}%`; }

/** One status change or wave change between consecutive observations. */
export interface Transition { at: string; status: Trend['status']; from: Trend['status'] | null; wave: number | undefined; reasons: string[] }

/**
 * Observations where the status or the wave changed, oldest first, with their reasons.
 *
 * @param trend Trend with observations ordered oldest first.
 * @returns Transitions, starting with the opening observation.
 */
export function transitions(trend: Pick<Trend, 'observations'>): Transition[] {
  const result: Transition[] = [];
  trend.observations.forEach((o, index) => {
    const previous = trend.observations[index - 1];
    if (!previous || previous.status !== o.status || (o.wave !== undefined && previous.wave !== o.wave)) result.push({ at: o.at, status: o.status, from: previous?.status ?? null, wave: o.wave, reasons: o.reasons });
  });
  return result;
}

/** 24h share over time from pre-trend buildup through each lifecycle stage, against pre-trend and end thresholds. */
export function LifecycleTimeline({ trend, topic }: { trend: Trend; topic?: Topic }) {
  const t = useT();
  const hasShare = trend.observations.some(o => o.share_24h !== null && o.share_24h !== undefined);
  const firstTrendTime = trend.observations[0]?.at ? new Date(trend.observations[0].at).getTime() : null;
  const preWindowMs = 72 * 3600 * 1000;
  const prePoints = (topic?.observations ?? [])
    .filter(o => {
      if (o.share_24h == null || firstTrendTime == null) return false;
      const ts = new Date(o.at).getTime();
      return ts < firstTrendTime && ts >= firstTrendTime - preWindowMs;
    })
    .map(o => ({ at: o.at, share: o.share_24h! * 100, status: 'PRE_TREND' as const }));
  const trendPoints = trend.observations.map(o => ({
    at: o.at,
    share: o.share_24h == null ? null : o.share_24h * 100,
    status: o.status,
  }));
  const combined = [...prePoints, ...trendPoints];
  const endPct = trend.end_level == null ? null : trend.end_level * 100;
  const beforePct = trend.pre_trend_share == null ? null : trend.pre_trend_share * 100;
  const data = combined.map(p => ({
    at: p.at,
    share: p.share,
    before: beforePct,
    ...(endPct != null ? { end: endPct } : {}),
  }));
  const series = [
    { key: 'share', label: t('24h share (%)') },
    { key: 'before', label: t('Before the trend (%)'), color: '#94a3b8' },
    ...(endPct != null ? [{ key: 'end', label: t('End threshold (%)'), color: '#ef4444' }] : []),
  ];
  const changes = transitions(trend);
  return <Panel title="Lifecycle timeline" description={hasShare ? t('Share of all collected posts over 24 hours, in percent. Grey line: the level before the trend opened ({pct}).', { pct: percent(trend.pre_trend_share, 2) }) : 'This trend was tracked before lifecycle v2, so only its states are shown.'}>
    {hasShare && <>
      <TimelineChart data={data} series={series}/>
      {combined.length > 0 && <div className="phase-strip" aria-label={t('Lifecycle phases')} style={{ display: 'flex', gap: 2, height: 8, marginTop: 8, marginBottom: 12, borderRadius: 4, overflow: 'hidden' }}>
        {combined.map(point => <span key={`${point.at}-${point.status}`} title={`${date(point.at)} · ${t(point.status)}`} style={{ flex: 1, background: phaseColors[point.status] ?? '#94a3b8' }}/>)}
      </div>}
    </>}
    <ol className="transition-list">{changes.map(change => <li key={change.at}>
      <time dateTime={change.at}>{date(change.at)}</time>
      <span>{change.from && <><Badge value={change.from}/> → </>}<Badge value={change.status}/>{change.wave && change.wave > 1 ? <small className="muted"> {t('wave {n}', { n: change.wave })}</small> : null}</span>
      <span className="muted">{change.reasons.map(reason => t(reasonText[reason] ?? reason)).join(' ')}</span>
    </li>)}</ol>
  </Panel>;
}

/** Numbers that answer how the trend spreads: posts and channels per window, platforms, seed share and concentration. */
export function SpreadPanel({ dynamics }: { dynamics: TrendDynamics | null | undefined }) {
  const t = useT();
  if (!dynamics) return <Panel title="How it spreads"><Empty title="Not measured yet" description="Spread numbers are computed from v0.5 on; they appear after the next evaluation."/></Panel>;
  const last = dynamics.windows.at(-1), previous = dynamics.windows.at(-2);
  return <Panel title="How it spreads" description={t('At {time}, over the last {count} windows of {hours} hours.', { time: date(dynamics.evaluated_at), count: dynamics.windows.length, hours: dynamics.window_hours })}>
    <div className="counter-grid">
      <div><strong>{date(dynamics.first_post_at)}</strong><span>{t('First post, on {source}', { source: sourceNames[dynamics.first_source] ?? dynamics.first_source })}</span></div>
      <div><strong>{number(last?.posts)}</strong><span>{t('Posts in the latest window')}{previous ? ` (${t('previous {count}', { count: number(previous.posts) })})` : ''}</span></div>
      <div><strong>{number(last?.channels)}</strong><span>{t('Channels in the latest window, {count} new', { count: number(last?.new_channels) })}</span></div>
      <div><strong>{percent(dynamics.outside_seed_share)}</strong><span>{t('Posts from channels outside the seed list')}</span></div>
      <div><strong>{percent(dynamics.top_channels_share)}</strong><span>{t('Posts from the 3 largest of {count} channels', { count: number(dynamics.channels) })}</span></div>
    </div>
    <h3 className="subheading">{t('Posts per window')}</h3>
    <ActivityBars data={dynamics.windows.map(w => ({ at: w.start, items: w.posts }))}/>
    <div className="two-col">
      <div><h3 className="subheading">{t('Platforms')}</h3><ul className="plain-list">{Object.entries(dynamics.source_shares).map(([source, share]) => <li key={source}>{sourceNames[source as keyof typeof sourceNames] ?? source}: <strong>{percent(share)}</strong></li>)}</ul></div>
      <div><h3 className="subheading">{t('Largest channels')}</h3>{dynamics.top_channels.length ? <ul className="plain-list">{dynamics.top_channels.map(c => <li key={c.channel}><code>{c.channel}</code>: <strong>{number(c.posts)}</strong> {t('posts')}</li>)}</ul> : <p className="muted">{t('No channel is known for these posts.')}</p>}</div>
    </div>
  </Panel>;
}
