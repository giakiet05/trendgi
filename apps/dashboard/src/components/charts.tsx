import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis, BarChart, Bar } from 'recharts';
import { date, number } from '../lib/format';
import { sources, sourceNames, type Source } from '../data/contracts';

const palette: Record<Source, string> = { threads: '#6366f1', tiktok: '#0891b2', youtube: '#dc2626', news: '#d97706' };

/** Plot observed values; connectNulls=false preserves gaps in unavailable data. */
export function TimelineChart({ data, series, height = 240 }: { data: object[]; series: { key: string; label: string; color?: string }[]; height?: number }) {
  return <div className="chart" style={{ height }} role="img" aria-label={series.map(s => s.label).join(', ')}><ResponsiveContainer width="100%" height="100%" minWidth={0}>
    <LineChart data={data} margin={{ top: 12, right: 16, left: -12, bottom: 6 }}><CartesianGrid strokeDasharray="3 6" vertical={false} stroke="var(--border)"/><XAxis dataKey="at" tickFormatter={value => date(String(value), true)} tick={{ fontSize: 10, fill: 'var(--muted)' }} axisLine={false} tickLine={false} minTickGap={36}/><YAxis tickFormatter={value => number(Number(value))} tick={{ fontSize: 11, fill: 'var(--muted)' }} axisLine={false} tickLine={false}/><Tooltip contentStyle={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 10, fontSize: 12 }} labelFormatter={value => date(String(value))}/>{series.map((item, index) => <Line key={item.key} type="monotone" dataKey={item.key} name={item.label} stroke={item.color || ['#3b82f6','#f59e0b','#8b5cf6'][index % 3]} strokeWidth={2} dot={false} activeDot={{ r: 4 }} connectNulls={false} isAnimationActive={false}/>)}</LineChart>
  </ResponsiveContainer></div>;
}

/** Show per-platform counts without implying collection covers the whole platform. */
export function SourceChart({ counts }: { counts: Partial<Record<Source, number>> }) { return <div className="source-distribution">{sources.map(source => <div key={source}><div className="source-distribution-label"><span><i style={{ background: palette[source] }}/>{sourceNames[source]}</span><strong>{number(counts[source])}</strong></div><div className="bar-track"><span style={{ background: palette[source], width: counts[source] == null ? '0%' : `${Math.max(1, (counts[source]! / Math.max(1, ...Object.values(counts).filter((v): v is number => v != null))) * 100)}%` }}/></div></div>)}</div>; }

/** Render a small scoped activity histogram with accessible descriptive text. */
export function ActivityBars({ data }: { data: { at: string; items: number }[] }) { return <div className="chart" style={{ height: 165 }} role="img" aria-label="Items per observation window"><ResponsiveContainer width="100%" height="100%" minWidth={0}><BarChart data={data}><XAxis dataKey="at" tickFormatter={value => date(String(value), true)} tick={{ fontSize: 10, fill: 'var(--muted)' }} axisLine={false} tickLine={false} minTickGap={24}/><Tooltip contentStyle={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 10 }} labelFormatter={value => date(String(value))}/><Bar dataKey="items" name="Item" fill="#3b82f6" radius={[2,2,0,0]} isAnimationActive={false}/></BarChart></ResponsiveContainer></div>; }
