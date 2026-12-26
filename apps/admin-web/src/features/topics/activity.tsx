import { CartesianGrid, Line, LineChart, ReferenceArea, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { ActivityBars } from '../../components/charts';
import { Badge, Empty, Panel, SourceBadge, statusNames } from '../../components/ui';
import { sourceNames, type OutageReason, type Source, type TopicDynamics, type TopicObservation, type TrendOpening } from '../../data/contracts';
import { date, number } from '../../lib/format';
import { useT } from '../../lib/i18n';

/** What each outcome of the opening rules means (docs/pipeline-overhaul-1/detect-trends.md). */
export const openingText: Record<TrendOpening['reason'], string> = {
  confirmed: 'Enough posts, channels and sources, and the LLM confirmed the topic as one story.',
  growing: 'Enough posts, channels and sources, and the topic grew fast enough for one the LLM has not confirmed.',
  few_posts: 'Too few posts in 24 hours.',
  few_channels: 'Too few channels post about it.',
  few_sources: 'Too few sources carry it.',
  not_passed: 'Too few of its posts were about its story in the latest check.',
  not_compared: 'It is new and looks like an older topic. The next run compares the two first.',
  not_growing: 'The LLM has not confirmed the topic, and it did not grow fast enough.',
};
/** Why a source counts as down. */
const outageText: Record<OutageReason, string> = { NO_CRAWL: 'no successful crawl', LOW_VOLUME: 'far fewer posts than usual' };
const statusColors: Record<string, string> = { EMERGING: '#2563eb', RISING: '#16a34a', FALLING: '#d97706' };
const statusFills: Record<string, string> = { EMERGING: 'rgba(37, 99, 235, 0.14)', RISING: 'rgba(22, 163, 74, 0.14)', FALLING: 'rgba(217, 119, 6, 0.14)' };

/** A stretch of consecutive runs during which the same trend kept the same direction. */
export interface TrendBand { trend: string; status: string; x1: number; x2: number }

/**
 * Group consecutive runs of one open trend and direction, half a step to each side so neighbours touch.
 * A run that ended its trend belongs to no band.
 * @param observations Runs of a topic, oldest first.
 */
export function trendBands(observations: readonly Pick<TopicObservation, 'trend_id' | 'trend_status'>[]): TrendBand[] {
  const bands: TrendBand[] = [], last = observations.length - 1;
  observations.forEach((run, index) => {
    if (!run.trend_id || !run.trend_status || !(run.trend_status in statusFills)) return;
    const x1 = Math.max(0, index - .5), x2 = Math.min(last, index + .5), previous = bands.at(-1);
    if (previous && previous.trend === run.trend_id && previous.status === run.trend_status && previous.x2 === x1) previous.x2 = x2;
    else bands.push({ trend: run.trend_id, status: run.trend_status, x1, x2 });
  });
  return bands;
}

/** Sources that were down in a run. */
function downSources(run: Pick<TopicObservation, 'down_sources'>): [Source, OutageReason][] { return Object.entries(run.down_sources ?? {}) as [Source, OutageReason][]; }

/** Figures of the run under the cursor: posts, channels, trend state and sources that were down. */
function RunTooltip({ active, payload }: { active?: boolean; payload?: { payload?: TopicObservation }[] }) {
  const t = useT(), run = active ? payload?.[0]?.payload : undefined;
  if (!run) return null;
  return <div className="chart-tooltip">
    <strong>{date(run.at)}</strong>
    <span>{t('{count} posts in 24h', { count: number(run.posts_24h) })} · {t('{count} channels', { count: number(run.channels_24h) })}</span>
    {run.trend_status && <span>{t('Trend')}: {t(statusNames[run.trend_status])}</span>}
    {downSources(run).map(([source, reason]) => <span key={source} className="chart-tooltip-warn">{sourceNames[source]}: {t(outageText[reason])}</span>)}
  </div>;
}

/**
 * Posts in the last 24 hours at every run of a topic, with the stretches of its trends shaded and the runs during
 * which a source was down marked, so a dip caused by missing data is not read as people losing interest.
 * @param observations Runs of the topic, oldest first.
 */
export function ActivityTimeline({ observations }: { observations: TopicObservation[] }) {
  const t = useT(), data = observations.map((run, index) => ({ ...run, index })), bands = trendBands(observations);
  const statuses = [...new Set(bands.map(band => band.status))], outages = data.filter(run => downSources(run).length > 0);
  return <Panel title="Posts in 24 hours" description="Posts published in the 24 hours before each run. Shaded: a trend was open. Hollow red dots: a source was down, so the count may be too low.">
    {data.length ? <>
      <div className="chart" style={{ height: 260 }} role="img" aria-label={t('Posts in 24 hours')}><ResponsiveContainer width="100%" height="100%" minWidth={0}>
        <LineChart data={data} margin={{ top: 12, right: 16, left: -8, bottom: 6 }}>
          {bands.map(band => <ReferenceArea key={`${band.trend}-${band.x1}`} x1={band.x1} x2={band.x2} fill={statusFills[band.status]} fillOpacity={1} ifOverflow="hidden"/>)}
          <CartesianGrid strokeDasharray="3 6" vertical={false} stroke="var(--border)"/>
          <XAxis dataKey="index" type="number" domain={[0, Math.max(1, data.length - 1)]} allowDecimals={false} tickFormatter={value => data[Math.round(Number(value))] ? date(data[Math.round(Number(value))].at) : ''}
            tick={{ fontSize: 10, fill: 'var(--muted)' }} axisLine={false} tickLine={false} minTickGap={40}/>
          <YAxis allowDecimals={false} tickFormatter={value => number(Number(value))} tick={{ fontSize: 11, fill: 'var(--muted)' }} axisLine={false} tickLine={false}/>
          <Tooltip content={<RunTooltip/>}/>
          <Line type="monotone" dataKey="posts_24h" name={t('Posts in 24 hours')} stroke="var(--primary)" strokeWidth={2.2} isAnimationActive={false} activeDot={{ r: 5 }}
            dot={(props: { cx?: number; cy?: number; payload?: TopicObservation; index?: number }) => {
              if (props.cx == null || props.cy == null || !props.payload) return <g key={`empty-${props.index}`}/>;
              const down = downSources(props.payload).length > 0;
              return <circle key={`run-${props.index}`} cx={props.cx} cy={props.cy} r={down ? 4 : 2.5} fill={down ? 'var(--surface)' : statusColors[props.payload.trend_status ?? ''] ?? 'var(--primary)'} stroke={down ? '#dc2626' : 'none'} strokeWidth={down ? 2 : 0}/>;
            }}/>
        </LineChart>
      </ResponsiveContainer></div>
      <div className="activity-legend">
        {statuses.map(status => <span key={status}><i style={{ background: statusColors[status] }}/>{t(statusNames[status])}</span>)}
        {outages.length > 0 && <span><i className="outage"/>{t('Source down in {count} runs', { count: number(outages.length) })}</span>}
      </div>
    </> : <Empty title="No runs recorded" description="The figures of each run appear here from the next pipeline run on. Archived topics have none."/>}
  </Panel>;
}

/** Runs of a topic with the figures the trend rules used, newest first. @param observations Runs, oldest first. @param limit Rows shown. */
export function RunFigures({ observations, limit = 12 }: { observations: TopicObservation[]; limit?: number }) {
  const t = useT(), runs = observations.slice(-limit).reverse();
  if (!runs.length) return null;
  return <Panel title="Figures of each run" description="What the opening and closing rules saw, newest run first.">
    <div className="table-wrap"><table><thead><tr><th>{t('Run at')}</th><th className="numeric">{t('Posts (24h)')}</th><th className="numeric">{t('24h before')}</th><th className="numeric">{t('Channels')}</th><th>{t('Sources')}</th><th>{t('Trend')}</th><th>{t('Notes')}</th></tr></thead><tbody>
      {runs.map(run => <tr key={run.id}>
        <td className="nowrap">{date(run.at)}</td>
        <td className="numeric"><strong>{number(run.posts_24h)}</strong></td>
        <td className="numeric">{number(run.previous_posts_24h)}</td>
        <td className="numeric">{number(run.channels_24h)}</td>
        <td><div className="source-stack">{(Object.entries(run.sources_24h) as [Source, number][]).filter(([, count]) => count > 0).map(([source, count]) => <span key={source} title={`${number(count)} ${t('posts')}`}><SourceBadge source={source}/></span>)}</div></td>
        <td>{run.trend_status ? <Badge value={run.trend_status}/> : <span className="muted">—</span>}</td>
        <td className="muted">{[run.opening ? t(openingText[run.opening.reason] ?? run.opening.reason) : null, run.low_streak ? t('Below the closing level for {count} runs in a row.', { count: number(run.low_streak) }) : null,
          ...downSources(run).map(([source, reason]) => `${sourceNames[source]}: ${t(outageText[reason])}.`)].filter(Boolean).join(' ') || '—'}</td>
      </tr>)}
    </tbody></table></div>
  </Panel>;
}

/** Percent text of a 0-1 share, or a dash. */
function percent(value: number | null | undefined): string { return value == null ? '—' : `${Math.round(value * 100)}%`; }

/** Numbers that answer how the topic spreads: posts and channels per window, platforms, seed share and concentration. */
export function SpreadPanel({ dynamics }: { dynamics: TopicDynamics | null }) {
  const t = useT();
  if (!dynamics) return <Panel title="How it spreads"><Empty title="Not measured yet" description="Spread numbers are measured by the next pipeline run."/></Panel>;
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
