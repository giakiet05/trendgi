import { RecordCard } from '../../components/records';
import { Link } from 'react-router';
import { useQuery } from '@tanstack/react-query';
import { ArrowRight, Inbox } from 'lucide-react';
import { usePreferences } from '../../app/context';
import { scraperApi } from '../../data/scraper-api';
import { currentVersion, pipelineApi } from '../../data/pipeline-api';
import { runSteps } from '../../data/demo-pipeline';
import type { PipelineSummary } from '../../data/contracts';
import { Badge, PageHeading, Panel, QueryState, Time } from '../../components/ui';
import { RunFeed, ScraperCards } from '../scrapers/tiles';
import { runLabel, stepLabel } from '../pipeline/pages';
import { kindIcons, stepIcons } from '../pipeline/icons';
import { useSummaries } from '../scrapers/hooks';
import { date, number } from '../../lib/format';
import { useVisible } from '../../lib/hooks';

/** The latest pipeline run as a strip of step icons, with the Kafka backlog and current document count beside it. */
function PipelineStrip({ summary }: { summary: PipelineSummary }) {
  const last = summary.latest_run, version = currentVersion(summary);
  const documents = summary.documents.find(v => v.version === version)?.documents;
  return <div className="pipeline-strip">
    {last ? <RecordCard as="div" className="processor-summary" to={`/admin/processing/runs/${last.id}`}>
      <div className="strip-head">
        <span className="kind-icon">{kindIcons[last.kind]}</span>
        <h3><Link className="record-title" to={`/admin/processing/runs/${last.id}`}>{runLabel(last)}</Link></h3>
        <Badge value={last.status}/>
        <span className="muted strip-time"><Time value={last.requested_at}/></span>
      </div>
      <ol className="strip-steps">{runSteps(last).map(step => <li key={step.name} className={`strip-step ${step.status.toLowerCase()}`} title={`${stepLabel(step.name)} · ${step.status.toLowerCase()}`}>
        {stepIcons[step.name] ?? null}<span>{stepLabel(step.name)}</span>
      </li>)}</ol>
      {last.kind === 'EVALUATE' && <p className="muted strip-note">Evaluated at T = {date(last.sealed?.evaluated_at ?? last.evaluated_at)}</p>}
    </RecordCard> : <p className="muted">No pipeline run yet.</p>}
    <div className="strip-figures">
      <div className={`strip-figure ${summary.backlog.pending > 0 ? 'attention' : ''}`}><Inbox size={16}/><strong>{summary.backlog.available ? number(summary.backlog.pending) : '—'}</strong><span>events waiting in Kafka</span></div>
      <div className="strip-figure"><strong>{documents == null ? '—' : number(documents)}</strong><span>documents{version ? ` (${version})` : ''}</span></div>
      <div className="strip-figure"><strong>{number(summary.items)}</strong><span>stored items</span></div>
    </div>
  </div>;
}

/** Operations at a glance: one tile per source, the pipeline as a strip of steps, and the latest scraper runs. */
export function AdminOverview() {
  const { mode } = usePreferences(), summaries = useSummaries(), visible = useVisible();
  const runs = useQuery({ queryKey: ['scraper', mode, 'runs', 'overview'], queryFn: ({ signal }) => scraperApi(mode).runs({ 'page[size]': 6, sort: '-requested_at' }, signal), refetchInterval: visible ? 10000 : false });
  const pipeline = useQuery({ queryKey: ['pipeline', mode, 'summary'], queryFn: ({ signal }) => pipelineApi(mode).summary(signal), refetchInterval: visible ? 10000 : false });
  return <>
    <PageHeading title="Operations overview" description="Health of collection and processing."/>
    <Panel title="Sources" action={<Link className="text-link" to="/admin/scrapers">Manage sources <ArrowRight size={14}/></Link>}>
      <QueryState query={summaries}>{summaries.data && <ScraperCards items={summaries.data}/>}</QueryState>
    </Panel>
    <div className="two-col wide-left">
      <Panel title="Processing" action={<Link className="text-link" to="/admin/processing">Processing runs <ArrowRight size={14}/></Link>}>
        <QueryState query={pipeline}>{pipeline.data && <PipelineStrip summary={pipeline.data}/>}</QueryState>
      </Panel>
      <Panel title="Recent scraper runs" action={<Link className="text-link" to="/admin/scrapers">Run history <ArrowRight size={14}/></Link>}>
        <QueryState query={runs}>{runs.data && <RunFeed runs={runs.data.items}/>}</QueryState>
      </Panel>
    </div>
  </>;
}
