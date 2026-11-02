import { RecordRow } from '../../components/records';
import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { v7 as uuid } from 'uuid';
import { Play, Plus, RotateCcw, Save } from 'lucide-react';
import { useDemo } from '../../app/context';
import { processingSteps, resumeProcessing, startProcessing, updateDemo } from '../../data/demo-store';
import type { ProcessorConfig } from '../../data/contracts';
import { Badge, BackLink, Button, Empty, ErrorBox, Field, Notice, PageHeading, Pagination, Panel, Stat, pageMeta } from '../../components/ui';
import { date, number, pageNumber, searchKey } from '../../lib/format';
import { useFilters } from '../../lib/hooks';
import { validateSchedule } from '../../lib/validation';
import { ScheduleFields } from '../scrapers/config-form';

export const stepNames: Record<string,string> = { VALIDATE:'Validate contract',QUALITY_FILTER:'Admission & quality filter',PERSIST_ITEMS:'Persist accepted items',EMBED:'Text embedding',CLUSTER:'Cluster content',MATCH_TOPICS:'Match topics',EVALUATE_TRENDS:'Evaluate trends',ANALYZE:'Analyze representative evidence' };

/** Manage named synthetic configs and inspect resumable demonstration runs. */
export function ProcessorPage() {
  const data = useDemo(), filters = useFilters(), navigate = useNavigate(), [error,setError] = useState<unknown>(null);
  const configs = data.processorConfigs.filter(c => searchKey(c.name).includes(searchKey(filters.params.get('q') || '')));
  const runs = data.processingRuns.filter(r => (!filters.params.get('status') || r.status === filters.params.get('status')) && (!filters.params.get('config') || r.processor_config_id === filters.params.get('config')));
  const page = pageNumber(filters.params.get('page'));
  /** Start a simulated run without sending control commands to real services. */
  function start(id: string) { try { setError(null); navigate(`/admin/processor/runs/${startProcessing(id)}`); } catch(error) { setError(error); } }
  return <><PageHeading title="Processor" description="All Processor operations on this screen are simulated. No live pipeline is called." action={<Link className="button primary" to="/admin/processor/configs/new"><Plus size={15}/>Create demo config</Link>}/><Notice>Preprocess and Process are logical stages. History is stored per step and attempt; demo step names are not the live Processor contract.</Notice><ErrorBox error={error}/><Panel title="Processor configurations" description="Named configurations with independent revisions and schedules"><div className="filters"><Field label="Find configuration"><input placeholder="Configuration name…" value={filters.params.get('q') || ''} onChange={e => filters.set('q',e.target.value)}/></Field></div>{configs.length ? <div className="table-wrap"><table><thead><tr><th>Configuration</th><th>Revision</th><th>Stored demo schedule</th><th>Updated</th><th>Actions</th></tr></thead><tbody>{configs.map(c => <RecordRow key={c.id} to={`/admin/processor/configs/${c.id}`}><td><Link className="record-title" to={`/admin/processor/configs/${c.id}`}>{c.name}</Link></td><td>r{c.revision}</td><td>{c.schedule.anchor_time} · {c.schedule.interval_minutes} minutes<small>{c.schedule.timezone} · {c.schedule.is_enabled ? 'Enabled (demo)' : 'Disabled'}</small></td><td>{date(c.updated_at)}</td><td><Button variant="secondary" disabled={data.processingRuns.some(r => r.status === 'RUNNING')} onClick={() => start(c.id)}><Play size={13}/>Run demo</Button></td></RecordRow>)}</tbody></table></div> : <Empty title="No matching configurations"/>}</Panel><Panel title="Demo pipeline history"><div className="filters"><Field label="Status"><select value={filters.params.get('status') || ''} onChange={e => filters.set('status',e.target.value)}><option value="">All statuses</option>{['RUNNING','COMPLETED','FAILED','UNKNOWN'].map(s => <option key={s} value={s}>{s}</option>)}</select></Field><Field label="Config"><select value={filters.params.get('config') || ''} onChange={e => filters.set('config',e.target.value)}><option value="">All configurations</option>{data.processorConfigs.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select></Field></div>{runs.length ? <div className="table-wrap"><table><thead><tr><th>Run</th><th>Status</th><th>Current step</th><th>Input / accepted</th><th>Started</th></tr></thead><tbody>{runs.slice((page-1)*8,page*8).map(run => <RecordRow key={run.id} to={`/admin/processor/runs/${run.id}`}><td><Link className="record-title" to={`/admin/processor/runs/${run.id}`}>{run.config_snapshot.name}</Link><small>{run.id.slice(-8)} · r{run.config_revision}</small></td><td><Badge value={run.status}/></td><td>{run.current_step ? stepNames[run.current_step] || run.current_step : 'Ended'}</td><td>{number(run.item_counts.input)} / {number(run.item_counts.accepted)}</td><td>{date(run.created_at)}</td></RecordRow>)}</tbody></table></div> : <Empty title="No matching runs"/>}<Pagination page={pageMeta(runs.length,page)} onPage={value => filters.set('page',String(value))}/></Panel></>;
}

/** Parse advanced demo config objects without accepting arrays or scalar values. */
export function parseConfigObject(raw: string, label: string): Record<string,unknown> {
  const value: unknown = JSON.parse(raw);
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error(`${label} must be a JSON object.`);
  return value as Record<string,unknown>;
}

/** Resolve named config identity before mounting a local editing session. */
export function ProcessorConfigPage() {
  const {id} = useParams(), data = useDemo(), config = data.processorConfigs.find(c => c.id === id);
  if (id !== 'new' && !config) return <Empty title="Processor configuration not found"/>;
  return <ProcessorConfigEditor key={id} config={config}/>;
}

/** Save synthetic config revisions; current running snapshots remain unchanged. */
function ProcessorConfigEditor({config}: {config?:ProcessorConfig}) {
  const navigate = useNavigate();
  const [draft,setDraft] = useState<ProcessorConfig>(() => config ? structuredClone(config) : {id:uuid(),name:'',revision:0,schedule:{is_enabled:false,timezone:'Asia/Ho_Chi_Minh',anchor_time:'06:00',interval_minutes:30},filter_config:{require_text:true},algorithm_config:{scoring_calibrated:false},updated_at:new Date().toISOString()});
  const [filter,setFilter] = useState(JSON.stringify(draft.filter_config,null,2)), [algorithm,setAlgorithm] = useState(JSON.stringify(draft.algorithm_config,null,2)), [error,setError] = useState<unknown>(null);
  /** Validate and commit one config without inventing backend algorithm semantics. */
  function save() {
    try {
      if (!draft.name.trim()) throw new Error('Enter a configuration name.');
      validateSchedule(draft.schedule);
      const next = {...draft,name:draft.name.trim(),filter_config:parseConfigObject(filter,'Filter config'),algorithm_config:parseConfigObject(algorithm,'Algorithm config'),revision:draft.revision+1,updated_at:new Date().toISOString()};
      updateDemo(state => { const current=state.processorConfigs.find(c=>c.id===draft.id);if(current&&current.revision!==draft.revision)throw new Error('The demo configuration changed. Reopen this page to compare.');state.processorConfigs=[next,...state.processorConfigs.filter(c=>c.id!==draft.id)]; });
      navigate('/admin/processor');
    } catch(error) { setError(error); }
  }
  return <><BackLink to="/admin/processor">Processor</BackLink><PageHeading title={config ? 'Edit Processor configuration' : 'Create Processor configuration'} description="Saved to demo data only. The live pipeline configuration is not modified."/><form onSubmit={e=>{e.preventDefault();save();}}><Panel title="Details and schedule"><Field label="Configuration name"><input autoFocus required value={draft.name} onChange={e=>setDraft({...draft,name:e.target.value})} placeholder="For example: Experimental pipeline"/></Field><div className="divider"/><ScheduleFields value={draft.schedule} onChange={schedule=>setDraft({...draft,schedule})}/><Notice>Saving a demo schedule does not start a scheduler. Use Run demo to simulate execution.</Notice></Panel><div className="two-col"><Panel title="Filter config" description="Sample admission/preprocessing configuration object."><Field label="Filter config JSON"><textarea className="code-input" rows={12} value={filter} onChange={e=>setFilter(e.target.value)} spellCheck={false}/></Field></Panel><Panel title="Algorithm config" description="Demo parameters do not imply a calibrated model or threshold."><Field label="Algorithm config JSON"><textarea className="code-input" rows={12} value={algorithm} onChange={e=>setAlgorithm(e.target.value)} spellCheck={false}/></Field></Panel></div><ErrorBox error={error}/><div className="form-actions"><Button variant="secondary" onClick={()=>navigate('/admin/processor')}>Cancel</Button><Button type="submit"><Save size={15}/>Save demo config</Button></div></form></>;
}

/** Inspect offsets, real-step attempts, checkpoints, and simulated output counts. */
export function ProcessingRunPage() {
  const {id} = useParams(), data = useDemo(), run = data.processingRuns.find(r=>r.id===id), [error,setError] = useState<unknown>(null);
  if(!run)return <Empty title="Processing run not found"/>;
  /** Append a fresh attempt for the interrupted step, preserving previous attempts. */
  function resume() { try {setError(null);resumeProcessing(run!.id);} catch(error){setError(error);} }
  /** Create an explicit synthetic interruption to exercise checkpoint recovery. */
  function interrupt() {updateDemo(state=>{const target=state.processingRuns.find(r=>r.id===id);if(!target||target.status!=='RUNNING')return;target.status='UNKNOWN';target.error='Simulated interruption; the final state needs confirmation.';const attempt=target.step_attempts.at(-1);if(attempt){attempt.status='FAILED';attempt.error=target.error;attempt.completed_at=new Date().toISOString();}});}
  return <><BackLink to="/admin/processor">Processor</BackLink><PageHeading title={run.config_snapshot.name} description={`Run ${run.id.slice(-8)} · Config snapshot r${run.config_revision}`} action={<>{run.status==='FAILED'&&<Button onClick={resume}><RotateCcw size={15}/>Retry failed step (demo)</Button>}{run.status==='UNKNOWN'&&<Button onClick={resume}>Resume from checkpoint (demo)</Button>}{run.status==='RUNNING'&&<Button variant="secondary" onClick={interrupt}>Simulate interruption</Button>}</>}/><Notice>The timeline and counters are simulated. No command is sent to Kafka or a live Processor.</Notice><ErrorBox error={error}/><div className="stats-grid"><Stat label="Pipeline status" value={<Badge value={run.status}/>} detail={run.current_step?stepNames[run.current_step]||run.current_step:'Finished'}/><Stat label="Input / accepted" value={`${number(run.item_counts.input)} / ${number(run.item_counts.accepted)}`} detail={`${number(run.item_counts.rejected)} rejected items · demo`}/><Stat label="Topic output" value={number(run.output_counts?.topics)} detail="Simulated counters; no real topics are created"/><Stat label="Trend output" value={number(run.output_counts?.trends)} detail="Simulated counters; no real trends are created"/></div>{run.error&&<Notice>{run.error}</Notice>}<Panel title="Execution steps" description="Preprocess: validate → quality filter → persist. Subsequent steps belong to Process."><div className="pipeline-steps">{processingSteps.map((step,index)=>{const attempt=run.step_attempts.filter(a=>a.step===step).at(-1);return <div key={step} className={`pipeline-step ${attempt?.status.toLowerCase()||''}`}><span className="step-number">{String(index+1).padStart(2,'0')}</span><div><strong>{stepNames[step]}</strong><small>{index<3?'Preprocess':'Process'} · {attempt?`Attempt ${attempt.attempt_number}`:'Not started'}</small></div>{attempt&&<Badge value={attempt.status}/>}</div>;})}</div></Panel><div className="two-col"><Panel title="Sealed Kafka input" description="Each range belongs to a topic and partition. These offsets are illustrative."><div className="table-wrap"><table><thead><tr><th>Topic</th><th>Partition</th><th>Start</th><th>Last</th></tr></thead><tbody>{run.offsets.map(o=><tr key={`${o.topic}-${o.partition}`}><td><code>{o.topic}</code></td><td>{o.partition}</td><td>{o.start_offset}</td><td>{o.last_offset}</td></tr>)}</tbody></table></div><div className="panel-note">Batch ID: <code>{run.batch_id}</code></div></Panel><Panel title="Config snapshot"><dl className="definition-list"><dt>Revision</dt><dd>{run.config_revision}</dd><dt>Started</dt><dd>{date(run.created_at)}</dd><dt>Completed</dt><dd>{date(run.completed_at)}</dd></dl><details><summary>View configuration snapshot</summary><pre>{JSON.stringify(run.config_snapshot,null,2)}</pre></details></Panel></div><Panel title="Step attempt history"><div className="table-wrap"><table><thead><tr><th>Step</th><th>Attempt</th><th>Status</th><th>Started</th><th>Finished</th><th>Error</th></tr></thead><tbody>{run.step_attempts.map(a=><tr key={a.id}><td>{stepNames[a.step]||a.step}</td><td>#{a.attempt_number}</td><td><Badge value={a.status}/></td><td className="nowrap">{date(a.started_at)}</td><td className="nowrap">{date(a.completed_at)}</td><td>{a.error||'None'}</td></tr>)}</tbody></table></div></Panel><Panel title="Explore demo data" description="The analytical demo dataset is independent of simulated run counters."><div className="row-actions"><Link className="button secondary" to="/user/topics">View Topic demo </Link><Link className="button secondary" to="/user/trends">View Trend demo </Link></div></Panel></>;
}
