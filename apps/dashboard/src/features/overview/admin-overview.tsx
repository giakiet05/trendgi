import { RecordCard } from '../../components/records';
import { Link } from 'react-router';
import { useQuery } from '@tanstack/react-query';
import { ArrowRight } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { scraperApi } from '../../data/scraper-api';
import { pipelineApi } from '../../data/pipeline-api';
import { runSteps } from '../../data/demo-pipeline';
import { Badge, PageHeading, Panel, QueryState, Stat } from '../../components/ui';
import { ScraperCards } from '../scrapers/pages';
import { RunTable } from '../scrapers/runs';
import { useSummaries } from '../scrapers/hooks';
import { date, number } from '../../lib/format';
import { useVisible } from '../../lib/hooks';

/** Present scraper control-plane health and the latest preprocessing run from the same data mode. */
export function AdminOverview() {
  const {mode}=usePreferences(),summaries=useSummaries(),visible=useVisible();
  const runs=useQuery({queryKey:['scraper',mode,'runs','overview'],queryFn:({signal})=>scraperApi(mode).runs({'page[size]':5,sort:'-requested_at'},signal),refetchInterval:visible?10000:false});
  const pipeline=useQuery({queryKey:['pipeline',mode,'summary'],queryFn:({signal})=>pipelineApi(mode).summary(signal),refetchInterval:visible?10000:false});
  const last=pipeline.data?.latest_run;
  return <><PageHeading title="Operations overview" description="Service readiness, run status, and collection health are shown separately." live={mode==='hybrid'}/><div className="stats-grid"><Stat label="Supported sources" value="04" detail="Threads · TikTok · YouTube · RSS"/><Stat label="Ready scrapers" value={summaries.data?`${summaries.data.filter(s=>s.service_status==='READY').length} / 4`:'Not available'} detail={mode==='hybrid'?'From private readiness probes':'Simulated readiness'}/><Stat label="Active scraper runs" value={summaries.data?number(summaries.data.filter(s=>s.last_run&&(s.last_run.status==='QUEUED'||s.last_run.status==='RUNNING')).length):'Not available'} detail="Based on the latest run per source"/><Stat label="Analysis documents" value={pipeline.data?number(pipeline.data.documents.reduce((sum,v)=>sum+v.documents,0)):'Not available'} detail={pipeline.data?`${number(pipeline.data.items)} stored items`:'Processor data unavailable'}/></div><Panel title="Ingestion sources" description="Current readiness and latest collection results" action={<Link className="text-link" to="/admin/scrapers">Manage sources <ArrowRight size={14}/></Link>}><QueryState query={summaries}>{summaries.data&&<ScraperCards items={summaries.data}/>}</QueryState></Panel><div className="two-col wide-left"><Panel title="Recent scraper runs" action={<Link className="text-link" to="/admin/runs">Run history <ArrowRight size={14}/></Link>}><QueryState query={runs}>{runs.data&&<RunTable runs={runs.data.items}/>}</QueryState></Panel><Panel title="Latest pipeline run" action={<Link className="text-link" to="/admin/pipeline">Pipeline <ArrowRight size={14}/></Link>}><QueryState query={pipeline}>{last?<RecordCard as="div" className="processor-summary" to={`/admin/pipeline/runs/${last.id}`}><Badge value={last.status}/><h3><Link className="record-title" to={`/admin/pipeline/runs/${last.id}`}>{last.kind==='INGEST'?'Ingest':'Reprocess'} · {last.id.slice(-8)}</Link></h3><p className="muted">{date(last.requested_at)}</p><div className="detail-pair"><span>Accepted events</span><strong>{number(runSteps(last).find(s=>s.name==='INGEST')?.attempts.filter(a=>a.status==='COMPLETED').at(-1)?.counts?.accepted??0)}</strong></div><div className="detail-pair"><span>Documents written</span><strong>{number(runSteps(last).find(s=>s.name==='BUILD_DOCUMENTS')?.attempts.filter(a=>a.status==='COMPLETED').at(-1)?.counts?.documents_written??0)}</strong></div></RecordCard>:<p className="muted">No pipeline run yet.</p>}</QueryState></Panel></div></>;
}
