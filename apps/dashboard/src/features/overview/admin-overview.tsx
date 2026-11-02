import { RecordCard } from '../../components/records';
import { Link } from 'react-router';
import { useQuery } from '@tanstack/react-query';
import { ArrowRight } from 'lucide-react';
import { useDemo, usePreferences } from '../../app/context';
import { scraperApi } from '../../data/scraper-api';
import { Badge, DataBadge, PageHeading, Panel, QueryState, Stat } from '../../components/ui';
import { ScraperCards } from '../scrapers/pages';
import { RunTable } from '../scrapers/runs';
import { useSummaries } from '../scrapers/hooks';
import { date, number } from '../../lib/format';
import { useVisible } from '../../lib/hooks';

/** Present live control-plane health alongside a separately labelled demo processor. */
export function AdminOverview() {
  const {mode}=usePreferences(),data=useDemo(),summaries=useSummaries(),visible=useVisible();
  const runs=useQuery({queryKey:['scraper',mode,'runs','overview'],queryFn:({signal})=>scraperApi(mode).runs({'page[size]':5,sort:'-requested_at'},signal),refetchInterval:visible?10000:false});
  const last=data.processingRuns[0];
  return <><PageHeading title="Operations overview" description="Service readiness, run status, and collection health are shown separately." live={mode==='hybrid'}/><div className="stats-grid"><Stat label="Supported sources" value="04" detail="Threads · TikTok · YouTube · RSS"/><Stat label="Ready scrapers" value={summaries.data?`${summaries.data.filter(s=>s.service_status==='READY').length} / 4`:'Not available'} detail={mode==='hybrid'?'From private readiness probes':'Simulated readiness'}/><Stat label="Active scraper runs" value={summaries.data?number(summaries.data.filter(s=>s.last_run&&(s.last_run.status==='QUEUED'||s.last_run.status==='RUNNING')).length):'Not available'} detail="Based on the latest run per source"/><Stat label="Processor" value={<DataBadge/>} detail="No live pipeline connected"/></div><Panel title="Ingestion sources" description="Current readiness and latest collection results" action={<Link className="text-link" to="/admin/scrapers">Manage sources <ArrowRight size={14}/></Link>}><QueryState query={summaries}>{summaries.data&&<ScraperCards items={summaries.data}/>}</QueryState></Panel><div className="two-col wide-left"><Panel title="Recent scraper runs" action={<Link className="text-link" to="/admin/runs">Run history <ArrowRight size={14}/></Link>}><QueryState query={runs}>{runs.data&&<RunTable runs={runs.data.items}/>}</QueryState></Panel><Panel title="Processor demo" action={<DataBadge/>}>{last&&<RecordCard as="div" className="processor-summary" to={`/admin/processor/runs/${last.id}`}><Badge value={last.status}/><h3><Link className="record-title" to={`/admin/processor/runs/${last.id}`}>{last.config_snapshot.name}</Link></h3><p className="muted">{date(last.created_at)}</p><div className="detail-pair"><span>Input</span><strong>{number(last.item_counts.input)}</strong></div><div className="detail-pair"><span>Accepted</span><strong>{number(last.item_counts.accepted)}</strong></div></RecordCard>}</Panel></div></>;
}
