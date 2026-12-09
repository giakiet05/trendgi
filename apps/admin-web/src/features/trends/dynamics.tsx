import { CartesianGrid, Line, LineChart, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { ActivityBars } from '../../components/charts';
import { Badge, Empty, Panel, statusNames } from '../../components/ui';
import { sourceNames, type Topic, type Trend, type TrendDynamics } from '../../data/contracts';
import { date, number } from '../../lib/format';
import { useT } from '../../lib/i18n';

/** Plain meaning of lifecycle reasons stored on trend observations (ADR-0019 and v0.4 round 3). */
const reasonText: Record<string, string> = {
  TREND_CREATED: 'Opened: the topic crossed the detection threshold.',
  TREND_DETECTED: 'Detection threshold crossed.',
  TREND_CONFIRMED: 'Confirmed: activity held strong after opening.',
  SUSTAINED_EVENT: 'Opened: sustained high-volume event across many channels.',
  ACTIVITY_INCREASING: 'Activity climbed past the previous peak.',
  GROWTH_STALLED: 'Growth leveled off near the peak.',
  ACTIVITY_FALLING: '24h share dropped below the dip threshold.',
  ACTIVITY_HIGH: 'Activity stayed high.',
  DWELL_HOLDING: 'Holding active while within the minimum dwell window.',
  GRACE_PERIOD_HOLDING: 'Below end threshold; waiting for the minimum falling window before ending.',
  BELOW_END_LEVEL_CONFIRMING: 'Below end threshold; waiting for confirmation before ending.',
  BACK_TO_PRE_TREND_LEVEL: 'Ended: 24h share stayed below the end threshold.',
  INACTIVE_LONG_ENOUGH: 'Ended after remaining inactive across consecutive runs.',
  STILL_ENDED: 'Remained below the end threshold.',
  REVIVED: 'Detected again after ending: continues as a new wave.',
  NOT_RISING: 'Dismissed: activity did not keep rising after opening.',
  NOT_SPREADING: 'Dismissed: topic stopped spreading outside seed channels.',
  WAITING_FOR_RISE: 'Waiting for activity to rise or hold after opening.',
  MANUAL_HIDDEN: 'Dismissed because a user hid the topic.',
  SCOPE_GENERAL: 'Ended: the topic was re-analyzed as a general subject, which never trends.',
  WAITING_FOR_DATA: 'Not enough data in this window yet.',
};

/** Dot and legend colors per lifecycle phase, aligned with User Web LifecycleChart. */
const phaseDotColors: Record<string, string> = {
  PRE_TREND: '#94a3b8',
  CANDIDATE: '#3b82f6',
  RISING: '#16a34a',
  STABLE: '#ea580c',
  PEAKED: '#ea580c',
  FALLING: '#64748b',
  ENDED: '#475569',
  DISMISSED: '#cbd5e1',
};

/** Subtle pastel background fills per lifecycle phase for ReferenceArea bands. */
const phaseBandFills: Record<string, string> = {
  PRE_TREND: 'rgba(148, 163, 184, 0.14)',
  CANDIDATE: 'rgba(59, 130, 246, 0.12)',
  RISING: 'rgba(22, 163, 74, 0.14)',
  STABLE: 'rgba(234, 88, 12, 0.14)',
  PEAKED: 'rgba(234, 88, 12, 0.14)',
  FALLING: 'rgba(100, 116, 139, 0.12)',
  ENDED: 'rgba(100, 116, 139, 0.08)',
  DISMISSED: 'rgba(148, 163, 184, 0.08)',
};

/** One point plotted on the lifecycle chart, indexed for seamless ReferenceArea phase bands. */
interface LifecycleChartPoint {
  idx: number;
  at: string;
  share: number | null;
  status: string;
  wave?: number;
}

/** One contiguous phase band spanning [x1, x2] in point-index coordinates. */
export interface PhaseBand {
  status: string;
  x1: number;
  x2: number;
}

/**
 * Group contiguous lifecycle points sharing the same status into half-step bands so
 * adjacent phases touch seamlessly and single-point phases stay visible.
 *
 * @param points Ordered lifecycle chart points.
 * @returns Contiguous phase bands clamped to the chart index domain.
 */
export function buildPhaseBands(points: readonly Pick<LifecycleChartPoint, 'status'>[]): PhaseBand[] {
  const bands: PhaseBand[] = [];
  const lastIdx = Math.max(0, points.length - 1);
  points.forEach((point, idx) => {
    const left = Math.max(0, idx - 0.5);
    const right = Math.min(lastIdx, idx + 0.5);
    const prev = bands.at(-1);
    if (prev && prev.status === point.status) {
      prev.x2 = right;
    } else {
      bands.push({ status: point.status, x1: left, x2: right });
    }
  });
  return bands;
}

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

/**
 * Custom interactive tooltip for the Admin lifecycle chart, showing timestamp, 24h share %,
 * phase label, and wave number when a trend has revived.
 */
function LifecycleTooltip({ active, payload }: { active?: boolean; payload?: { payload?: LifecycleChartPoint }[] }) {
  const t = useT();
  const point = active ? payload?.[0]?.payload : undefined;
  if (!point) return null;
  const phaseLabel = t(statusNames[point.status] ?? point.status);
  const dotColor = phaseDotColors[point.status] ?? '#2563eb';
  return (
    <div style={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 10, padding: '8px 10px', fontSize: 12, boxShadow: '0 4px 12px rgba(0,0,0,0.08)' }}>
      <div style={{ fontWeight: 600, marginBottom: 4 }}>{date(point.at)}</div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 2 }}>
        <span style={{ display: 'inline-block', width: 8, height: 8, borderRadius: 999, background: dotColor }}/>
        <span>{phaseLabel}{point.wave && point.wave > 1 ? ` · ${t('wave {n}', { n: point.wave })}` : ''}</span>
      </div>
      <div>
        <span className="muted">{t('24h share (%)')}: </span>
        <strong>{point.share == null ? '—' : `${point.share.toFixed(2)}%`}</strong>
      </div>
    </div>
  );
}

/**
 * 24h share over time from pre-trend buildup (up to 120h) through each lifecycle stage,
 * rendered with phase background bands, status-colored dots, and dashed threshold reference lines.
 *
 * @param props.trend Trend with ordered observations and lifecycle thresholds.
 * @param props.topic Optional parent topic providing pre-trend observations.
 * @returns Panel containing the lifecycle chart, legend, and state transition list.
 */
export function LifecycleTimeline({ trend, topic }: { trend: Trend; topic?: Topic }) {
  const t = useT();
  const hasShare = trend.observations.some(o => o.share_24h !== null && o.share_24h !== undefined);
  const firstTrendTime = trend.observations[0]?.at ? new Date(trend.observations[0].at).getTime() : null;
  const preWindowMs = 120 * 3600 * 1000;
  const prePoints = (topic?.observations ?? [])
    .filter(o => {
      if (o.share_24h == null || firstTrendTime == null) return false;
      const ts = new Date(o.at).getTime();
      return ts < firstTrendTime && ts >= firstTrendTime - preWindowMs;
    })
    .map(o => ({ at: o.at, share: o.share_24h! * 100, status: 'PRE_TREND' as const, wave: undefined as number | undefined }));
  const trendPoints = trend.observations.map(o => ({
    at: o.at,
    share: o.share_24h == null ? null : o.share_24h * 100,
    status: o.status,
    wave: o.wave,
  }));
  const combined: LifecycleChartPoint[] = [...prePoints, ...trendPoints].map((point, idx) => ({ ...point, idx }));
  const endPct = trend.end_level == null ? null : trend.end_level * 100;
  const beforePct = trend.pre_trend_share == null ? null : trend.pre_trend_share * 100;
  const validShares = combined.map(p => p.share).filter((v): v is number => v !== null && Number.isFinite(v));
  const yMax = Math.max(0.5, ...validShares, beforePct ?? 0, endPct ?? 0) * 1.1;
  const bands = buildPhaseBands(combined);
  const seenPhases = Array.from(new Set(combined.map(p => p.status)));
  const lastIdx = Math.max(0, combined.length - 1);
  const changes = transitions(trend);
  return <Panel title="Lifecycle timeline" description={hasShare ? t('Share of all collected posts over 24 hours, in percent. Grey line: the level before the trend opened ({pct}).', { pct: percent(trend.pre_trend_share, 2) }) : 'This trend was tracked before lifecycle v2, so only its states are shown.'}>
    {hasShare && combined.length > 0 && <>
      <div className="chart" style={{ height: 240 }} role="img" aria-label={t('Lifecycle timeline')}>
        <ResponsiveContainer width="100%" height="100%" minWidth={0}>
          <LineChart data={combined} margin={{ top: 12, right: 16, left: 0, bottom: 6 }}>
            {bands.map(band => (
              <ReferenceArea
                key={`${band.status}-${band.x1}`}
                x1={band.x1}
                x2={band.x2}
                y1={0}
                y2={yMax}
                fill={phaseBandFills[band.status] ?? 'transparent'}
                fillOpacity={1}
                ifOverflow="hidden"
              />
            ))}
            <CartesianGrid strokeDasharray="3 6" vertical={false} stroke="var(--border)"/>
            <XAxis
              dataKey="idx"
              type="number"
              domain={[0, lastIdx]}
              allowDecimals={false}
              tickFormatter={value => {
                const point = combined[Math.round(Number(value))];
                return point ? date(point.at) : '';
              }}
              tick={{ fontSize: 10, fill: 'var(--muted)' }}
              axisLine={false}
              tickLine={false}
              minTickGap={40}
            />
            <YAxis
              domain={[0, yMax]}
              tickFormatter={value => `${Number(value).toFixed(Number(value) >= 10 ? 0 : 1)}%`}
              tick={{ fontSize: 11, fill: 'var(--muted)' }}
              axisLine={false}
              tickLine={false}
              width={44}
            />
            <Tooltip content={<LifecycleTooltip />}/>
            {beforePct !== null && (
              <ReferenceLine y={beforePct} stroke="#94a3b8" strokeWidth={1.3} strokeDasharray="5 4"/>
            )}
            {endPct !== null && (
              <ReferenceLine y={endPct} stroke="#ef4444" strokeWidth={1.3} strokeDasharray="4 4"/>
            )}
            <Line
              type="monotone"
              dataKey="share"
              name={t('24h share (%)')}
              stroke="var(--primary, #2563eb)"
              strokeWidth={2.2}
              connectNulls={false}
              isAnimationActive={false}
              dot={(props: { cx?: number; cy?: number; payload?: LifecycleChartPoint; index?: number }) => {
                if (props.cx == null || props.cy == null || !props.payload || props.payload.share == null) {
                  return <g key={`empty-${props.index ?? 0}`}/>;
                }
                const fill = phaseDotColors[props.payload.status] ?? '#2563eb';
                return <circle key={`dot-${props.index ?? 0}`} cx={props.cx} cy={props.cy} r={3.5} fill={fill} stroke="var(--surface, #fff)" strokeWidth={1.2}/>;
              }}
              activeDot={{ r: 5, strokeWidth: 2 }}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <div className="lifecycle-legend" aria-label={t('Lifecycle phases')} style={{ display: 'flex', flexWrap: 'wrap', gap: '6px 14px', fontSize: 12, color: 'var(--muted)', marginTop: 6, marginBottom: 14 }}>
        {seenPhases.map(phase => (
          <span key={phase} style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
            <i style={{ display: 'inline-block', width: 9, height: 9, borderRadius: 999, background: phaseDotColors[phase] ?? '#94a3b8' }}/>
            {t(statusNames[phase] ?? phase)}
          </span>
        ))}
        {beforePct !== null && (
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
            <i style={{ display: 'inline-block', width: 14, borderTop: '2px dashed #94a3b8' }}/>
            {t('Before the trend (%)')} ({beforePct.toFixed(2)}%)
          </span>
        )}
        {endPct !== null && (
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
            <i style={{ display: 'inline-block', width: 14, borderTop: '2px dashed #ef4444' }}/>
            {t('End threshold (%)')} ({endPct.toFixed(2)}%)
          </span>
        )}
      </div>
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
