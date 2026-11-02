import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createDemoState } from './fixtures';
import { advanceDemo, demoSnapshot, demoStorageWarning, processingSteps, resetDemo, resumeProcessing, startProcessing, updateDemo } from './demo-store';
import { demoPage, scraperApi } from './scraper-api';
import { ApiError, request, requestPage } from './client';
import { filterTrends } from '../features/trends/pages';

beforeEach(()=>{localStorage.clear();resetDemo();});

describe('relational analytical fixtures',()=>{
  it('connects every topic, trend and evidence identity with explicit missing data',()=>{const data=createDemoState(new Date('2026-11-01T00:00:00Z'));expect(data.topics).toHaveLength(12);for(const trend of data.trends){expect(data.topics.some(t=>t.id===trend.topic_id)).toBe(true);for(const id of trend.evidence_ids)expect(data.items.some(i=>i.id===id)).toBe(true);}expect(data.items.some(i=>i.topic_id===null)).toBe(true);expect(data.trends.some(t=>t.analysis===null&&t.observations.at(-1)?.score===null)).toBe(true);expect(data.items.some(i=>i.observations.at(-1)?.metrics.shares===0)).toBe(true);});
  it('filters source/risk/state and keeps absent scores after observed scores',()=>{const data=demoSnapshot();const results=filterTrends(data.trends,data.items,new URLSearchParams('status=RISING&source=news'));expect(results.length).toBeGreaterThan(0);expect(results.every(t=>t.status==='RISING')).toBe(true);const sorted=filterTrends(data.trends,data.items,new URLSearchParams('sort=score'));expect(sorted.at(-1)?.observations.at(-1)?.score).toBeNull();expect(filterTrends(data.trends,data.items,new URLSearchParams('q=DOES_NOT_EXIST'))).toEqual([]);});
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
  it('retries only the failed step and retains completed checkpoints',()=>{const original=demoSnapshot().processingRuns[0];const completed=original.step_attempts.filter(a=>a.status==='COMPLETED').map(a=>a.id);resumeProcessing(original.id);const resumed=demoSnapshot().processingRuns[0];expect(resumed.step_attempts.at(-1)?.attempt_number).toBe(2);expect(resumed.step_attempts.filter(a=>a.status==='COMPLETED').map(a=>a.id)).toEqual(completed);const base=Date.now();for(let i=1;i<=processingSteps.length;i++)advanceDemo(base+i*3000);expect(demoSnapshot().processingRuns[0].status).toBe('COMPLETED');expect(demoSnapshot().processingRuns[0].step_attempts.some(a=>a.status==='FAILED')).toBe(true);});
  it('freezes config snapshots and rejects parallel simulated pipelines',()=>{const config=demoSnapshot().processorConfigs[0],id=startProcessing(config.id);updateDemo(state=>{state.processorConfigs[0].name='Changed later';});expect(demoSnapshot().processingRuns.find(r=>r.id===id)?.config_snapshot.name).toBe(config.name);expect(()=>startProcessing(config.id)).toThrow();});
  it('retains session functionality when local storage is unavailable',()=>{vi.spyOn(Storage.prototype,'setItem').mockImplementation(()=>{throw new Error('quota');});updateDemo(s=>{s.configs[0].is_enabled=false;});expect(demoSnapshot().configs[0].is_enabled).toBe(false);expect(demoStorageWarning()).toContain('Could not save');});
  it('resets only namespaced demo data',()=>{localStorage.setItem('unrelated','keep');const id=demoSnapshot().topics[0].id;resetDemo();expect(demoSnapshot().topics[0].id).not.toBe(id);expect(localStorage.getItem('unrelated')).toBe('keep');});
});

describe('live boundary',()=>{
  it('never falls back to demo on network failure',async()=>{const fetchMock=vi.fn().mockRejectedValue(new TypeError('offline'));vi.stubGlobal('fetch',fetchMock);await expect(scraperApi('hybrid').summaries()).rejects.toMatchObject({code:'NETWORK_ERROR'});expect(fetchMock).toHaveBeenCalledTimes(1);vi.unstubAllGlobals();});
  it('preserves field errors and request IDs',async()=>{vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(JSON.stringify({success:false,error:{code:'VALIDATION_FAILED',message:'Invalid',details:[{field:'query',message:'duplicate'}],request_id:'req-test'}}),{status:422,headers:{'Content-Type':'application/json'}})));await expect(request('/api/test')).rejects.toMatchObject({code:'VALIDATION_FAILED',details:[{field:'query',message:'duplicate'}],requestId:'req-test'});vi.unstubAllGlobals();});
  it('rejects non-JSON and missing page metadata instead of showing an empty success',async()=>{vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response('<html>error</html>',{status:502})));await expect(request('/api/test')).rejects.toBeInstanceOf(ApiError);vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(JSON.stringify({success:true,data:[],meta:{}}))));await expect(requestPage('/api/test')).rejects.toMatchObject({code:'INVALID_RESPONSE'});vi.unstubAllGlobals();});
});
