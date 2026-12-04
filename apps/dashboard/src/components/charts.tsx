import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis, BarChart, Bar } from 'recharts';
import { date, day, number } from '../lib/format';
import { sources, sourceNames, type Source, type TopicDay } from '../data/contracts';
import { useT } from '../lib/i18n';

/** One stable color per source, shared by every chart so a source reads the same everywhere. */
export const palette: Record<Source, string> = { threads: '#6366f1', tiktok: '#0891b2', youtube: '#dc2626', news: '#d97706', facebook: '#2563eb' };

/** Plot observed values; connectNulls=false preserves gaps in unavailable data. */
export function TimelineChart({ data, series, height = 240 }: { data: object[]; series: { key: string; label: string; color?: string }[]; height?: number }) {
  return <div className="chart" style={{ height }} role="img" aria-label={series.map(s => s.label).join(', ')}><ResponsiveContainer width="100%" height="100%" minWidth={0}>
    <LineChart data={data} margin={{ top: 12, right: 16, left: -12, bottom: 6 }}><CartesianGrid strokeDasharray="3 6" vertical={false} stroke="var(--border)"/><XAxis dataKey="at" tickFormatter={value => date(String(value))} tick={{ fontSize: 10, fill: 'var(--muted)' }} axisLine={false} tickLine={false} minTickGap={36}/><YAxis tickFormatter={value => number(Number(value))} tick={{ fontSize: 11, fill: 'var(--muted)' }} axisLine={false} tickLine={false}/><Tooltip contentStyle={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 10, fontSize: 12 }} labelFormatter={value => date(String(value))}/>{series.map((item, index) => <Line key={item.key} type="monotone" dataKey={item.key} name={item.label} stroke={item.color || ['#3b82f6','#f59e0b','#8b5cf6'][index % 3]} strokeWidth={2} dot={false} activeDot={{ r: 4 }} connectNulls={false} isAnimationActive={false}/>)}</LineChart>
  </ResponsiveContainer></div>;
}

/** Show per-platform counts without implying collection covers the whole platform. */
export function SourceChart({ counts }: { counts: Partial<Record<Source, number>> }) { return <div className="source-distribution">{sources.map(source => <div key={source}><div className="source-distribution-label"><span><i style={{ background: palette[source] }}/>{sourceNames[source]}</span><strong>{number(counts[source])}</strong></div><div className="bar-track"><span style={{ background: palette[source], width: counts[source] == null ? '0%' : `${Math.max(1, (counts[source]! / Math.max(1, ...Object.values(counts).filter((v): v is number => v != null))) * 100)}%` }}/></div></div>)}</div>; }

/** Render a small scoped activity histogram with accessible descriptive text. */
export function ActivityBars({ data }: { data: { at: string; items: number }[] }) {
  const t = useT();
  return <div className="chart" style={{ height: 165 }} role="img" aria-label={t('Items per observation window')}><ResponsiveContainer width="100%" height="100%" minWidth={0}><BarChart data={data}><XAxis dataKey="at" tickFormatter={value => date(String(value))} tick={{ fontSize: 10, fill: 'var(--muted)' }} axisLine={false} tickLine={false} minTickGap={24}/><Tooltip contentStyle={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 10 }} labelFormatter={value => date(String(value))}/><Bar dataKey="items" name={t('Item')} fill="#3b82f6" radius={[2,2,0,0]} isAnimationActive={false}/></BarChart></ResponsiveContainer></div>;
}

/** Total of a partial per-source count map. */
export function total(counts: Partial<Record<Source, number>>): number { return sources.reduce((sum, source) => sum + (counts[source] ?? 0), 0); }

/**
 * Thin stacked bar of a source mix, e.g. the members of one topic per platform.
 * The accessible label lists every non-zero share, so color is never the only carrier.
 */
export function SourceMix({ counts }: { counts: Partial<Record<Source, number>> }) {
  const t = useT();
  const sum = total(counts);
  const parts = sources.filter(source => (counts[source] ?? 0) > 0);
  const label = parts.map(source => `${sourceNames[source]} ${Math.round((counts[source]! / sum) * 100)}%`).join(', ');
  if (!sum) return <span className="muted text-xs">{t('No posts')}</span>;
  return <div className="source-mix" role="img" aria-label={label} title={label}>{parts.map(source => <span key={source} style={{ background: palette[source], width: `${(counts[source]! / sum) * 100}%` }}/>)}</div>;
}

/** Tiny inline line of daily totals; scale-free, meant only to show the shape of activity. */
export function Sparkline({ values, width = 96, height = 26 }: { values: number[]; width?: number; height?: number }) {
  if (values.length < 2) return <span className="muted text-xs">—</span>;
  const max = Math.max(...values, 1), step = width / (values.length - 1);
  const points = values.map((value, index) => `${(index * step).toFixed(1)},${(height - 2 - (value / max) * (height - 4)).toFixed(1)}`).join(' ');
  return <svg className="sparkline" width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`Daily posts: ${values.join(', ')}`}>
    <polyline points={points} fill="none" stroke="var(--primary)" strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round"/>
  </svg>;
}

/** Posts per publication day stacked by source; days are already local (UTC+7) calendar days. */
export function DailySourceBars({ days, height = 240 }: { days: TopicDay[]; height?: number }) {
  const data = days.map(entry => ({ day: day(entry.date), ...entry.counts }));
  const present = sources.filter(source => days.some(entry => (entry.counts[source] ?? 0) > 0));
  return <div className="chart" style={{ height }} role="img" aria-label={`Posts per day by source over ${days.length} days`}><ResponsiveContainer width="100%" height="100%" minWidth={0}>
    <BarChart data={data} margin={{ top: 8, right: 8, left: -14, bottom: 0 }}>
      <CartesianGrid strokeDasharray="3 6" vertical={false} stroke="var(--border)"/>
      <XAxis dataKey="day" tick={{ fontSize: 11, fill: 'var(--muted)' }} axisLine={false} tickLine={false} minTickGap={8}/>
      <YAxis allowDecimals={false} tickFormatter={value => number(Number(value))} tick={{ fontSize: 11, fill: 'var(--muted)' }} axisLine={false} tickLine={false}/>
      <Tooltip cursor={{ fill: 'var(--surface-alt)' }} contentStyle={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 10, fontSize: 12 }}/>
      <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 12 }}/>
      {present.map((source, index) => <Bar key={source} dataKey={source} name={sourceNames[source]} stackId="day" fill={palette[source]} radius={index === present.length - 1 ? [3, 3, 0, 0] : 0} isAnimationActive={false}/>)}
    </BarChart>
  </ResponsiveContainer></div>;
}
