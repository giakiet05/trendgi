import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createDemoState } from './fixtures';
import { advanceDemo, demoSnapshot, demoStorageWarning, resetDemo, updateDemo } from './demo-store';
import { demoPage, scraperApi } from './scraper-api';
import { demoBacklog, demoDocument, pipelineApi } from './pipeline-api';
import { DEMO_STEP_MS, runSteps } from './demo-pipeline';
import { ApiError, request, requestPage } from './client';
import { fetchAnalytics } from './analytics-api';
import { filterTrends } from '../features/trends/pages';
import { filterTopics } from '../features/topics/pages';
import { topicTitle } from '../features/analytics/parts';

beforeEach(()=>{localStorage.clear();resetDemo();});

describe('relational analytical fixtures',()=>{
  it('connects every topic, trend and evidence identity with explicit missing data',()=>{const data=createDemoState(new Date('2026-11-01T00:00:00Z'));expect(data.topics).toHaveLength(12);for(const trend of data.trends){expect(data.topics.some(t=>t.id===trend.topic_id)).toBe(true);for(const id of trend.evidence_ids)expect(data.items.some(i=>i.id===id)).toBe(true);}expect(data.items.some(i=>i.topic_id===null)).toBe(true);expect(data.trends.some(t=>t.analysis===null&&t.observations.at(-1)?.score===null)).toBe(true);expect(data.items.some(i=>i.observations.at(-1)?.metrics.shares===0)).toBe(true);});
  it('filters source/risk/state and keeps absent scores after observed scores',()=>{const data=demoSnapshot();const results=filterTrends(data.trends,data.items,new URLSearchParams('status=RISING&source=news'));expect(results.length).toBeGreaterThan(0);expect(results.every(t=>t.status==='RISING')).toBe(true);const sorted=filterTrends(data.trends,data.items,new URLSearchParams('sort=score'));expect(sorted.at(-1)?.observations.at(-1)?.score).toBeNull();expect(filterTrends(data.trends,data.items,new URLSearchParams('q=DOES_NOT_EXIST'))).toEqual([]);});
  it('names topics from the LLM analysis and hides flagged ones on request',()=>{const data=demoSnapshot();const flagged=data.topics.filter(t=>t.analysis?.flagged);expect(flagged.length).toBeGreaterThan(0);expect(data.topics.some(t=>t.analysis===null)).toBe(true);expect(filterTopics(data.topics,new URLSearchParams('hide_flagged=1')).some(t=>t.analysis?.flagged)).toBe(false);expect(filterTopics(data.topics,new URLSearchParams()).length).toBe(data.topics.length);expect(topicTitle({name:'vàng, giá',analysis:null})).toBe('vàng, giá');expect(topicTitle({name:'vàng, giá',analysis:{...flagged[0].analysis!,name:'Giá vàng'}})).toBe('Giá vàng');const summary=flagged[0].analysis!.summary!.split(' ').slice(0,3).join(' ');expect(filterTopics(data.topics,new URLSearchParams(`q=${summary}`)).length).toBeGreaterThan(0);});
  it('provides a stable nonmutating page and an honest out-of-range result',()=>{const items=[{id:'2',name:'b'},{id:'1',name:'b'}];expect(demoPage(items,{'page[size]':1},'name').items[0].id).toBe('1');expect(items[0].id).toBe('2');expect(demoPage(items,{'page[number]':3,'page[size]':1},'name').items).toEqual([]);});
});

describe('demo scraper provider',()=>{
  it.each(['ALL','SEEDS','KEYWORDS'] as const)('freezes %s targets and rejects cross-scope replay',async scope=>{
    const api=scraperApi('demo'),state=demoSnapshot();
    const seeds=state.seeds.filter(s=>s.source==='threads'&&s.is_active).length,keywords=state.keywords.filter(k=>k.source==='threads'&&k.is_active).length;
    const run=await api.start('threads','scoped-command',scope);
    expect(run.target_scope).toBe(scope);expect(run.counts.targets_requested).toBe((scope==='KEYWORDS'?0:seeds)+(scope==='SEEDS'?0:keywords));
    updateDemo(s=>{s.seeds=[];s.keywords=[];});
    expect((await api.start('threads','scoped-command',scope)).id).toBe(run.id);
    await expect(api.start('threads','scoped-command',scope==='ALL'?'SEEDS':'ALL')).rejects.toMatchObject({code:'IDEMPOTENCY_KEY_REUSED'});
  });
  it('does not fall back to seeds when keyword-only selection is empty',async()=>{
    updateDemo(s=>{s.keywords=s.keywords.filter(k=>k.source!=='threads');});
    await expect(scraperApi('demo').start('threads','empty-keywords','KEYWORDS')).rejects.toMatchObject({code:'NO_ACTIVE_TARGETS'});
    await expect(scraperApi('demo').start('news','unsupported','KEYWORDS')).rejects.toMatchObject({code:'SOURCE_CAPABILITY_UNSUPPORTED'});
  });
  it('preserves revision on no-op writes but still rejects a stale no-op',async()=>{
    const api=scraperApi('demo'),original=await api.config('news');
    expect(await api.saveConfig({...original,runtime_overrides:{}})).toEqual(original);
    const saved=await api.saveConfig({...original,schedule:{...original.schedule,interval_minutes:45}});
    expect(saved.revision).toBe(original.revision+1);
    await expect(api.saveConfig(original)).rejects.toMatchObject({code:'CONFIG_REVISION_CONFLICT'});
  });
  it('normalizes unique targets and preserves immutable provenance',async()=>{
    const api=scraperApi('demo'),keyword=await api.saveKeyword('threads',{query:'  CUSTOM   QUERY ',is_active:true});expect(keyword.query).toBe('custom query');
    await expect(api.saveKeyword('threads',{query:'custom query',is_active:false})).rejects.toMatchObject({code:'DUPLICATE_KEYWORD'});
    const topicKeyword=demoSnapshot().keywords.find(k=>k.origin.type==='TOPIC')!;
    const saved=await api.saveKeyword(topicKeyword.source,{query:'updated topic',is_active:false},topicKeyword.id);expect(saved.origin).toEqual(topicKeyword.origin);expect(saved.created_at).toBe(topicKeyword.created_at);
    await expect(api.keywords('news',{})).rejects.toMatchObject({code:'SOURCE_CAPABILITY_UNSUPPORTED'});
  });
  it('enforces config revision and keeps blank overrides null',async()=>{const api=scraperApi('demo'),config=await api.config('news');const saved=await api.saveConfig({...config,is_enabled:false,runtime_overrides:null});expect(saved.revision).toBe(config.revision+1);await expect(api.saveConfig(config)).rejects.toMatchObject({code:'CONFIG_REVISION_CONFLICT'});});
  it('replays commands, guards active source and advances only synthetic metadata',async()=>{const api=scraperApi('demo'),run=await api.start('news','command-one');expect((await api.start('news','command-one')).id).toBe(run.id);await expect(api.start('threads','command-one')).rejects.toMatchObject({code:'IDEMPOTENCY_KEY_REUSED'});await expect(api.start('news','command-two')).rejects.toMatchObject({code:'SCRAPER_RUN_ALREADY_ACTIVE'});advanceDemo(Date.parse(run.requested_at)+6000);const completed=await api.run(run.id);expect(completed.status).toBe('COMPLETED');expect(completed.counts.items_published).toBeGreaterThan(0);expect(demoSnapshot().items).toHaveLength(72);});
  it('keeps inactivity and missing targets visible as domain errors',async()=>{const api=scraperApi('demo');await expect(api.start('youtube','disabled')).rejects.toMatchObject({code:'SCRAPER_DISABLED'});updateDemo(s=>{s.seeds=s.seeds.filter(i=>i.source!=='news');});await expect(api.start('news','empty')).rejects.toMatchObject({code:'NO_ACTIVE_TARGETS'});});
});

describe('demo pipeline and persistence',()=>{
  it('drops retired demo stores instead of reporting damaged data',()=>{localStorage.setItem('thesis.dashboard.demo.v1','{"version":1}');localStorage.setItem('thesis.dashboard.demo.v2','{"version":2}');localStorage.setItem('thesis.dashboard.demo.v3','{"version":3}');localStorage.setItem('thesis.dashboard.demo.v4','{"version":4}');localStorage.setItem('thesis.dashboard.demo.v5','{"version":5}');resetDemo();for(const version of [1,2,3,4,5])expect(localStorage.getItem(`thesis.dashboard.demo.v${version}`)).toBeNull();expect(demoSnapshot().version).toBe(6);});
  it('builds demo topics whose size, source mix and daily activity agree',()=>{resetDemo();for(const topic of demoSnapshot().topics){const daily=topic.daily.reduce((sum,entry)=>sum+Object.values(entry.counts).reduce((a,b)=>a+(b??0),0),0);expect(topic.size).toBe(daily);expect(Object.values(topic.sources).reduce((a,b)=>a+(b??0),0)).toBe(topic.size);expect(topic.keywords.length).toBeGreaterThan(0);expect(topic.representative_ids.length).toBe(3);}});
  it('retains session functionality when local storage is unavailable',()=>{vi.spyOn(Storage.prototype,'setItem').mockImplementation(()=>{throw new Error('quota');});updateDemo(s=>{s.configs[0].is_enabled=false;});expect(demoSnapshot().configs[0].is_enabled).toBe(false);expect(demoStorageWarning()).toContain('Could not save');});
  it('resets only namespaced demo data',()=>{localStorage.setItem('unrelated','keep');const id=demoSnapshot().topics[0].id;resetDemo();expect(demoSnapshot().topics[0].id).not.toBe(id);expect(localStorage.getItem('unrelated')).toBe('keep');});
});

describe('live boundary',()=>{
  it('never falls back to demo on network failure',async()=>{const fetchMock=vi.fn().mockRejectedValue(new TypeError('offline'));vi.stubGlobal('fetch',fetchMock);await expect(scraperApi('hybrid').summaries()).rejects.toMatchObject({code:'NETWORK_ERROR'});expect(fetchMock).toHaveBeenCalledTimes(1);vi.unstubAllGlobals();});
  it('preserves field errors and request IDs',async()=>{vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(JSON.stringify({success:false,error:{code:'VALIDATION_FAILED',message:'Invalid',details:[{field:'query',message:'duplicate'}],request_id:'req-test'}}),{status:422,headers:{'Content-Type':'application/json'}})));await expect(request('/api/test')).rejects.toMatchObject({code:'VALIDATION_FAILED',details:[{field:'query',message:'duplicate'}],requestId:'req-test'});vi.unstubAllGlobals();});
  it('rejects non-JSON and missing page metadata instead of showing an empty success',async()=>{vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response('<html>error</html>',{status:502})));await expect(request('/api/test')).rejects.toBeInstanceOf(ApiError);vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(JSON.stringify({success:true,data:[],meta:{}}))));await expect(requestPage('/api/test')).rejects.toMatchObject({code:'INVALID_RESPONSE'});vi.unstubAllGlobals();});
});

describe('pipeline provider',()=>{
  const stepCountsOf=(run:{stages:{steps:{name:string;attempts:{counts:Record<string,number>|null}[]}[]}[]},name:string)=>run.stages.flatMap(s=>s.steps).find(s=>s.name===name)!.attempts.at(-1)!.counts!;
  const statuses=(run:{stages:{steps:{status:string}[]}[]})=>runSteps(run as never).map(s=>s.status);
  it('serves demo runs in the live shape with stages, attempts and filters',async()=>{const api=pipelineApi('demo');const all=await api.runs({});expect(all.items.map(r=>r.kind).sort()).toEqual(['INGEST','REPROCESS']);const ingest=(await api.runs({'filter[kind]':'INGEST'})).items[0];expect(ingest.stages.map(s=>s.name)).toEqual(['PREPROCESSING','PROCESSING']);expect(ingest.stages[1].steps.map(s=>s.name)).toEqual(['SELECT_DOCUMENTS','EMBED_DOCUMENTS','FILTER_OFF_QUERY','CLUSTER_DOCUMENTS','MATCH_TOPICS','ANALYZE_TOPICS','EVALUATE_TRENDS']);expect(ingest.stages[1].steps.every(s=>s.status==='COMPLETED')).toBe(true);expect(ingest.sealed?.evaluated_at).toBeTruthy();expect(runSteps(ingest).find(s=>s.name==='STORE_OBSERVATIONS')!.attempts.map(a=>a.status)).toEqual(['FAILED','COMPLETED']);expect((await api.runs({'filter[status]':'FAILED'})).items[0].kind).toBe('REPROCESS');await expect(api.run('missing')).rejects.toMatchObject({code:'PIPELINE_RUN_NOT_FOUND'});});
  it('runs steps in order, pauses at the boundary, resumes and completes',async()=>{const api=pipelineApi('demo');let now=Date.now();const key=crypto.randomUUID();const run=await api.create('INGEST',null,key);expect((await api.create('INGEST',null,key)).id).toBe(run.id);await expect(api.create('INGEST',null,crypto.randomUUID())).rejects.toMatchObject({code:'PIPELINE_RUN_ALREADY_ACTIVE'});
    expect(statuses(run)).toEqual(['RUNNING',...Array(10).fill('PENDING')]);const paused=await api.control(run.id,'pause',0);expect(paused.status).toBe('PAUSE_REQUESTED');
    now+=DEMO_STEP_MS+10;advanceDemo(now);let current=await api.run(run.id);expect(current.status).toBe('PAUSED');expect(statuses(current)).toEqual(['COMPLETED',...Array(10).fill('PENDING')]);expect(current.sealed?.offsets.length).toBeGreaterThan(0);
    advanceDemo(now+5000);expect((await api.run(run.id)).status).toBe('PAUSED');await expect(api.control(run.id,'resume',0)).rejects.toMatchObject({code:'PIPELINE_CONTROL_CONFLICT'});
    current=await api.control(run.id,'resume',1);expect(current.status).toBe('RUNNING');expect(statuses(current)).toEqual(['COMPLETED','RUNNING',...Array(9).fill('PENDING')]);
    for(let i=0;i<14;i++){now+=DEMO_STEP_MS+10;advanceDemo(now);}current=await api.run(run.id);expect(current.status).toBe('COMPLETED');expect(statuses(current)).toEqual(Array(11).fill('COMPLETED'));expect(stepCountsOf(current,'CLUSTER_DOCUMENTS').clusters).toBeGreaterThan(0);expect(stepCountsOf(current,'ANALYZE_TOPICS').topics_analyzed).toBeGreaterThan(0);});
  it('cancels a running step and retries a failed run with a new attempt',async()=>{const api=pipelineApi('demo');let now=Date.now();const run=await api.create('INGEST',null,crypto.randomUUID());const cancelling=await api.control(run.id,'cancel',0);expect(cancelling.status).toBe('CANCEL_REQUESTED');expect(statuses(cancelling)[0]).toBe('CANCEL_REQUESTED');
    now+=DEMO_STEP_MS+10;advanceDemo(now);const cancelled=await api.run(run.id);expect(cancelled.status).toBe('CANCELLED');await expect(api.control(run.id,'retry',1)).rejects.toMatchObject({code:'PIPELINE_CONTROL_CONFLICT'});
    const failed=(await api.runs({'filter[status]':'FAILED'})).items[0];const retried=await api.control(failed.id,'retry',failed.control_revision);const build=runSteps(retried).find(s=>s.name==='BUILD_DOCUMENTS')!;expect(retried.status).toBe('RUNNING');expect(build.attempts.map(a=>a.number)).toEqual([1,2]);expect(runSteps(retried)[0].attempts).toHaveLength(1);
    for(let i=0;i<9;i++){now+=DEMO_STEP_MS+10;advanceDemo(now);}expect((await api.run(failed.id)).status).toBe('COMPLETED');});
  it('evaluates at a chosen time, in order only',async()=>{const api=pipelineApi('demo');let now=Date.now();await expect(api.create('EVALUATE',null,crypto.randomUUID())).rejects.toMatchObject({code:'VALIDATION_FAILED'});await expect(api.create('EVALUATE',null,crypto.randomUUID(),new Date(now+3600_000).toISOString())).rejects.toMatchObject({code:'VALIDATION_FAILED'});await expect(api.create('EVALUATE',null,crypto.randomUUID(),'2020-01-01T00:00:00.000Z')).rejects.toMatchObject({code:'PIPELINE_EVALUATION_OUT_OF_ORDER'});
    const at=new Date(now-60_000).toISOString();const run=await api.create('EVALUATE',null,crypto.randomUUID(),at);expect(runSteps(run).map(s=>s.name)).toEqual(['SEAL_INPUT','SELECT_DOCUMENTS','EMBED_DOCUMENTS','FILTER_OFF_QUERY','CLUSTER_DOCUMENTS','MATCH_TOPICS','ANALYZE_TOPICS','EVALUATE_TRENDS']);for(let i=0;i<10;i++){now+=DEMO_STEP_MS+10;advanceDemo(now);}const done=await api.run(run.id);expect(done.status).toBe('COMPLETED');expect(done.sealed?.evaluated_at).toBe(at);});
  it('reports Kafka backlog relative to the last completed ingest run',async()=>{const summary=await pipelineApi('demo').summary();expect(summary.backlog.available).toBe(true);expect(summary.backlog.pending).toBe(summary.backlog.partitions.reduce((s,p)=>s+p.pending,0));expect(summary.backlog.pending).toBeGreaterThan(0);const last=demoSnapshot().pipelineRuns.find(r=>r.kind==='INGEST'&&r.status==='COMPLETED')!;expect(summary.backlog.partitions.map(p=>p.next)).toEqual(last.sealed!.offsets.map(o=>o.end_offset));expect(demoBacklog([])).toEqual({available:true,pending:0,expired:0,partitions:[]});});
  it('derives flagged documents and filters them like the server',async()=>{const api=pipelineApi('demo'),item=demoSnapshot().items[0];const doc=demoDocument({...item,title:'  Bão  ',text:'  Bão  '},'run');expect(doc.analysis_text).toBe('Bão');expect(doc.text_parts.map(p=>p.part)).toEqual(['title']);expect(doc.flags).toEqual({empty_text:false,short_text:true});expect(demoDocument({...item,title:null,text:' '},'run').flags.empty_text).toBe(true);const page=await api.documents({'page[size]':5});expect(page.items).toHaveLength(5);const word=page.items[0].analysis_text.split(' ')[0];const found=await api.documents({'filter[q]':word.toUpperCase(),'page[size]':100});expect(found.items.every(d=>d.analysis_text.toLocaleLowerCase('vi').includes(word.toLocaleLowerCase('vi')))).toBe(true);const detail=await api.document(page.items[0].id);expect(detail.observations.length).toBe(detail.item?.observation_count);await expect(api.document('missing')).rejects.toMatchObject({code:'ITEM_DOCUMENT_NOT_FOUND'});});
  it('sends commands to the pipeline endpoints with idempotency and revisions',async()=>{const fetchMock=vi.fn().mockImplementation(async()=>new Response(JSON.stringify({success:true,data:{id:'r'},meta:{}}),{status:202}));vi.stubGlobal('fetch',fetchMock);await pipelineApi('hybrid').create('REPROCESS',{sources:null,last_seen_from:'2026-11-01T00:00:00.000Z',last_seen_until:'2026-11-02T00:00:00.000Z'},'key-1');let [url,init]=fetchMock.mock.calls[0];expect(url).toBe('/api/v1/pipeline/runs');expect(init.method).toBe('POST');expect(init.headers['Idempotency-Key']).toBe('key-1');expect(JSON.parse(init.body).criteria.sources).toBeNull();
    await pipelineApi('hybrid').create('INGEST',null,'key-2');expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({kind:'INGEST'});await pipelineApi('hybrid').create('EVALUATE',null,'key-3','2026-11-04T12:00:00.000Z');expect(JSON.parse(fetchMock.mock.calls.at(-1)![1].body)).toEqual({kind:'EVALUATE',evaluated_at:'2026-11-04T12:00:00.000Z'});fetchMock.mockClear();await pipelineApi('hybrid').control('r','pause',3);[url,init]=fetchMock.mock.calls[0];expect(url).toBe('/api/v1/pipeline/runs/r/pause');expect(JSON.parse(init.body)).toEqual({expected_control_revision:3});
    vi.stubGlobal('fetch',vi.fn().mockRejectedValue(new TypeError('offline')));await expect(pipelineApi('hybrid').summary()).rejects.toMatchObject({code:'NETWORK_ERROR'});vi.unstubAllGlobals();});
});

describe('analytics provider',()=>{
  it('reads the Backend snapshot envelope',async()=>{const body={topics:[],trends:[],items:[],updated_at:null};const fetchMock=vi.fn().mockResolvedValue(new Response(JSON.stringify({success:true,data:body,meta:{}})));vi.stubGlobal('fetch',fetchMock);await expect(fetchAnalytics()).resolves.toEqual(body);expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/analytics/snapshot');vi.unstubAllGlobals();});
});
