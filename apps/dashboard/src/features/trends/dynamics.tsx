import { ActivityBars, TimelineChart } from '../../components/charts';
import { Badge, Empty, Panel } from '../../components/ui';
import { sourceNames, type Trend, type TrendDynamics } from '../../data/contracts';
import { date, number } from '../../lib/format';

/** Plain meaning of lifecycle reasons stored on trend observations (ADR-0019 and v0.4 round 3). */
const reasonText: Record<string, string> = {
  TREND_CREATED: 'Opened: the topic crossed the detection threshold.',
  TREND_DETECTED: 'Detection threshold crossed.',
  REVIVED: 'Detected again after ending: continues as a new wave.',
  MANUAL_HIDDEN: 'Dismissed because a user hid the topic.',
  SCOPE_GENERAL: 'Ended: the topic was re-analyzed as a general subject, which never trends.',
  WAITING_FOR_DATA: 'Not enough data in this window yet.',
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

/** 24h share over time against the frozen pre-trend level, then each state change with its reason. */
export function LifecycleTimeline({ trend }: { trend: Trend }) {
  const hasShare = trend.observations.some(o => o.share_24h !== null && o.share_24h !== undefined);
  const data = trend.observations.map(o => ({ at: o.at, share: o.share_24h == null ? null : o.share_24h * 100, before: trend.pre_trend_share == null ? null : trend.pre_trend_share * 100 }));
  const changes = transitions(trend);
  return <Panel title="Lifecycle timeline" description={hasShare ? `Share of all collected posts over 24 hours, in percent. Grey line: the level before the trend opened (${percent(trend.pre_trend_share, 2)}).` : 'This trend was tracked before lifecycle v2, so only its states are shown.'}>
    {hasShare && <TimelineChart data={data} series={[{ key: 'share', label: '24h share (%)' }, { key: 'before', label: 'Before the trend (%)', color: '#94a3b8' }]}/>}
    <ol className="transition-list">{changes.map(change => <li key={change.at}>
      <time dateTime={change.at}>{date(change.at)}</time>
      <span>{change.from && <><Badge value={change.from}/> → </>}<Badge value={change.status}/>{change.wave && change.wave > 1 ? <small className="muted"> wave {change.wave}</small> : null}</span>
      <span className="muted">{change.reasons.map(reason => reasonText[reason] ?? reason).join(' ')}</span>
    </li>)}</ol>
  </Panel>;
}

/** Numbers that answer how the trend spreads: posts and channels per window, platforms, seed share and concentration. */
export function SpreadPanel({ dynamics }: { dynamics: TrendDynamics | null | undefined }) {
  if (!dynamics) return <Panel title="How it spreads"><Empty title="Not measured yet" description="Spread numbers are computed from v0.5 on; they appear after the next evaluation."/></Panel>;
  const last = dynamics.windows.at(-1), previous = dynamics.windows.at(-2);
  return <Panel title="How it spreads" description={`At ${date(dynamics.evaluated_at)}, over the last ${dynamics.windows.length} windows of ${dynamics.window_hours} hours.`}>
    <div className="counter-grid">
      <div><strong>{date(dynamics.first_post_at)}</strong><span>First post, on {sourceNames[dynamics.first_source] ?? dynamics.first_source}</span></div>
      <div><strong>{number(last?.posts)}</strong><span>Posts in the latest window{previous ? ` (previous ${number(previous.posts)})` : ''}</span></div>
      <div><strong>{number(last?.channels)}</strong><span>Channels in the latest window, {number(last?.new_channels)} new</span></div>
      <div><strong>{percent(dynamics.outside_seed_share)}</strong><span>Posts from channels outside the seed list</span></div>
      <div><strong>{percent(dynamics.top_channels_share)}</strong><span>Posts from the 3 largest of {number(dynamics.channels)} channels</span></div>
      <div><strong>Not measured</strong><span>Engagement change (needs repeated crawls of the same posts)</span></div>
    </div>
    <h3 className="subheading">Posts per window</h3>
    <ActivityBars data={dynamics.windows.map(w => ({ at: w.start, items: w.posts }))}/>
    <div className="two-col">
      <div><h3 className="subheading">Platforms</h3><ul className="plain-list">{Object.entries(dynamics.source_shares).map(([source, share]) => <li key={source}>{sourceNames[source as keyof typeof sourceNames] ?? source}: <strong>{percent(share)}</strong></li>)}</ul></div>
      <div><h3 className="subheading">Largest channels</h3>{dynamics.top_channels.length ? <ul className="plain-list">{dynamics.top_channels.map(c => <li key={c.channel}><code>{c.channel}</code>: <strong>{number(c.posts)}</strong> posts</li>)}</ul> : <p className="muted">No channel is known for these posts.</p>}</div>
    </div>
  </Panel>;
}
