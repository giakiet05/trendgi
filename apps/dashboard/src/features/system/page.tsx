import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Moon, RefreshCw, RotateCcw, Sun } from 'lucide-react';
import { useDemo, usePreferences } from '../../app/context';
import { demoStorageWarning, resetDemo } from '../../data/demo-store';
import { Badge, Button, DataBadge, ErrorBox, Field, Modal, Notice, PageHeading, Panel } from '../../components/ui';
import { date } from '../../lib/format';
import { useVisible } from '../../lib/hooks';

/** Probe the backend through the same-origin proxy without fabricating Mongo status. */
async function backendReady(signal: AbortSignal): Promise<{ready:boolean;checked_at:string}> {
  const response=await fetch('/backend/readyz',{signal:AbortSignal.any([signal,AbortSignal.timeout(6000)])});
  const body: unknown=await response.json();
  if(!body||typeof body!=='object'||!('status' in body))throw new Error('Invalid readiness response.');
  if(response.status!==200&&response.status!==503)throw new Error(`The backend returned HTTP ${response.status}.`);
  return {ready:response.status===200&&(body as {status:string}).status==='ready',checked_at:new Date().toISOString()};
}

/** Control only public UI preferences and namespaced synthetic records. */
export function SystemPage() {
  const {mode,setMode,theme,setTheme,storageError}=usePreferences(),data=useDemo(),visible=useVisible(),[confirm,setConfirm]=useState(false),[reset,setReset]=useState(false);
  const backend=useQuery({queryKey:['backend','readiness'],queryFn:({signal})=>backendReady(signal),enabled:mode==='hybrid',refetchInterval:mode==='hybrid'&&visible?10000:false,retry:false});
  return <><PageHeading title="System" description="Display and connection settings. No service credentials or API keys are stored here."/><div className="two-col"><Panel title="Data sources"><Field label="Dashboard mode"><select value={mode} onChange={e=>setMode(e.target.value==='demo'?'demo':'hybrid')}><option value="hybrid">Live scraper and pipeline API + analytical demo</option><option value="demo">All demo data, standalone</option></select></Field><div className="divider"/><div className="detail-pair"><span>Topics, trends, and items</span><DataBadge/></div>{['Scraper','Pipeline'].map(label=><div className="detail-pair" key={label}><span>{label}</span><DataBadge live={mode==='hybrid'}/></div>)}<Notice>Live API errors remain visible. The dashboard never silently substitutes demo data.</Notice></Panel><Panel title="Backend readiness" action={<Button variant="ghost" disabled={mode==='demo'} onClick={()=>{void backend.refetch();}} aria-label="Check backend"><RefreshCw size={16}/></Button>}>{mode==='demo'?<Notice>Standalone demo mode requires no backend and sends no readiness requests.</Notice>:<><Badge value={backend.isPending?'RUNNING':backend.error?'UNREACHABLE':backend.data?.ready?'READY':'NOT_READY'}/><p className="body-copy muted mt">Readiness checks backend-owned dependencies, currently MongoDB. It does not establish Kafka or Processor health.</p><ErrorBox error={backend.error} retry={()=>{void backend.refetch();}}/><p className="muted text-xs">Checked at: {date(backend.data?.checked_at)}</p></>}</Panel></div><div className="two-col"><Panel title="Appearance"><div className="theme-options"><Button variant={theme==='light'?'primary':'secondary'} onClick={()=>setTheme('light')}><Sun size={16}/>Light</Button><Button variant={theme==='dark'?'primary':'secondary'} onClick={()=>setTheme('dark')}><Moon size={16}/>Dark</Button></div><div className="detail-pair"><span>Display timezone</span><strong>Asia/Ho_Chi_Minh</strong></div><p className="muted text-sm">API timestamps remain UTC. Displayed times use UTC+7.</p>{storageError&&<Notice>{storageError}</Notice>}</Panel><Panel title="Demo data"><p className="body-copy">Demo changes are stored separately in this browser. Reset only replaces synthetic data and never sends delete commands to the backend.</p><div className="detail-pair"><span>Demo updated</span><span>{date(data.updated_at)}</span></div>{demoStorageWarning()&&<Notice>{demoStorageWarning()}</Notice>}{reset&&<Notice success>Demo data has been reset.</Notice>}<Button variant="secondary" onClick={()=>setConfirm(true)}><RotateCcw size={15}/>Reset data demo</Button></Panel></div><Notice>This internal application has no login yet. User/Admin tabs organize the interface and are not permission boundaries.</Notice><Modal open={confirm} onOpenChange={setConfirm} title="Reset demo data?" description="Your demo changes in this browser will be replaced with a new synthetic dataset."><div className="form-actions"><Button variant="secondary" onClick={()=>setConfirm(false)}>Cancel</Button><Button variant="danger" onClick={()=>{resetDemo();setConfirm(false);setReset(true);}}>Reset demo</Button></div></Modal></>;
}
