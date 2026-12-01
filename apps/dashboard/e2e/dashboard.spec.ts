import { test, expect, type Page } from '@playwright/test';
import type { DemoState } from '../src/data/contracts';
import { itemTitle } from '../src/lib/format';

/** Seed explicit demo mode before any React query is mounted. */
async function demoMode(page:Page) {await page.addInitScript(()=>localStorage.setItem('thesis.dashboard.mode','demo'));}

/** Read only synthetic browser fixtures, never real service credentials. */
async function demoData(page:Page):Promise<DemoState>{await expect.poll(()=>page.evaluate(()=>localStorage.getItem('thesis.dashboard.demo.v10'))).not.toBeNull();return page.evaluate(()=>JSON.parse(localStorage.getItem('thesis.dashboard.demo.v10')!));}

test.describe('complete demo workspace',()=>{
  test.beforeEach(async({page})=>{await demoMode(page);});

  for(const scope of ['ALL','SEEDS','KEYWORDS'] as const){
    test(`dispatches ${scope} with the selected target count`,async({page})=>{
      await page.goto('/admin/scrapers/threads');
      const before=await demoData(page);
      const count=(scope==='KEYWORDS'?0:before.seeds.filter(s=>s.source==='threads'&&s.is_active).length)+(scope==='SEEDS'?0:before.keywords.filter(k=>k.source==='threads'&&k.is_active).length);
      await page.getByRole('button',{name:'Run now'}).click();
      await page.getByLabel('Collect targets').selectOption(scope);
      if(scope==='KEYWORDS') await page.screenshot({path:'test-results/run-scope-selector.png',fullPage:true});
      await page.getByRole('button',{name:'Simulate run',exact:true}).click();
      await expect(page).toHaveURL(/\/admin\/scrapers\/runs\//);
      const run=(await demoData(page)).runs.find(r=>r.id===page.url().split('/').at(-1))!;
      expect(run.target_scope).toBe(scope);expect(run.counts.targets_requested).toBe(count);
      await expect(page.locator('dt').filter({hasText:'Target scope'})).toBeVisible();
    });
  }

  test('shows defaults and resets unsaved configuration without increasing revision',async({page})=>{
    await page.goto('/admin/scrapers/threads');
    const save=page.getByRole('button',{name:'Save configuration'}),reset=page.getByRole('button',{name:'Reset changes'}),limit=page.getByLabel('Items per seed',{exact:true});
    await expect(save).toBeDisabled();await expect(limit).toHaveAttribute('placeholder','100');
    await expect(page.getByText(/^Default 100 · saved/)).toHaveCount(0);
    const revision=(await demoData(page)).configs[0].revision;
    await limit.fill('200');await page.getByLabel('Interval (minutes)').fill('45');await expect(save).toBeEnabled();
    await reset.click();await expect(limit).toHaveValue('');await expect(page.getByLabel('Interval (minutes)')).toHaveValue('30');await expect(save).toBeDisabled();
    expect((await demoData(page)).configs[0].revision).toBe(revision);
    await limit.fill('200');await save.click();await expect(save).toBeDisabled();
    expect((await demoData(page)).configs[0].revision).toBe(revision+1);
    await expect(page.getByText('Default 100 · saved 200',{exact:true})).toBeVisible();
    await page.getByRole('button',{name:'Clear overrides'}).click();await expect(limit).toHaveValue('');
    await reset.click();await expect(limit).toHaveValue('200');await expect(save).toBeDisabled();
    await page.evaluate(()=>window.scrollTo(0,0));
    await page.screenshot({path:'test-results/config-defaults-reset.png',fullPage:true});
  });

  test('uses English controls, Socitrend branding, platform marks and record title links',async({page})=>{
    await page.goto('/admin/scrapers');
    await expect(page.locator('html')).toHaveAttribute('lang','en');
    await expect(page).toHaveTitle('Socitrend — Trend monitoring');
    await expect(page.getByRole('link',{name:'Socitrend',exact:true})).toBeVisible();
    await expect(page.locator('.scraper-card')).toHaveCount(4);
    await expect(page.getByRole('link',{name:'Manage',exact:true})).toHaveCount(0);
    await expect(page.locator('.scraper-card a.record-title')).toHaveCount(4);
    for(const source of ['threads','tiktok','youtube']){
      const mark=page.locator(`.scraper-card .source-mark.${source} img`);
      await expect(mark).toBeVisible();
      await expect.poll(()=>mark.evaluate((img:HTMLImageElement)=>img.complete&&img.naturalWidth>0)).toBe(true);
    }
    await expect(page.locator('.icon-link')).toHaveCount(0);
    await page.locator('.scraper-card a.record-title').first().click();
    await expect(page.getByRole('button',{name:'Save configuration'})).toBeVisible();
    await page.goto('/admin/insights');
    await expect(page.getByText('Posts in topics',{exact:true})).toBeVisible();
    await page.goto('/admin/trends');
    await expect(page.getByRole('columnheader',{name:'Actions',exact:true})).toHaveCount(0);
    await page.locator('tbody tr').first().locator('a.record-title').click();
    await expect(page).toHaveURL(/\/admin\/trends\//);
  });

  test('navigates every analytical screen and retains detail identity after reload',async({page})=>{
    const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));
    await page.goto('/admin/insights');await expect(page.getByRole('heading',{name:'Insights'})).toBeVisible();
    const data=await demoData(page),trend=data.trends[0],topic=data.topics[0],item=data.items[0];
    for(const [route,title] of [['/admin/trends','Trends'],[`/admin/trends/${trend.id}`,trend.title],['/admin/topics','Topics'],[`/admin/topics/${topic.id}`,topic.name],['/admin/items','Explore items'],[`/admin/items/${item.id}`,itemTitle(item)]]){
      await page.goto(route);await expect(page.getByRole('heading',{level:1,name:title,exact:true})).toBeVisible();
      await page.reload();await expect(page.getByRole('heading',{level:1,name:title,exact:true})).toBeVisible();
    }
    expect(errors).toEqual([]);
  });

  test('filters, paginates, preserves query URLs and distinguishes missing analysis',async({page})=>{
    await page.goto('/admin/trends');await page.getByLabel('Search',{exact:true}).fill('Metro');
    await expect(page.locator('tbody tr')).toHaveCount(1);expect(new URL(page.url()).searchParams.get('q')).toBe('Metro');
    await page.getByLabel('Status',{exact:true}).selectOption('ALL');await expect(page.locator('tbody tr')).toHaveCount(2);
    await page.getByLabel('Status',{exact:true}).selectOption('RISING');await expect(page.locator('tbody tr')).toHaveCount(1);
    await page.reload();await expect(page.getByLabel('Search',{exact:true})).toHaveValue('Metro');
    await page.getByRole('button',{name:'Clear filters'}).click();await expect(page.getByLabel('Search',{exact:true})).toHaveValue('');await page.getByLabel('Status',{exact:true}).selectOption('ALL');await expect(page.getByRole('button',{name:'Next page'})).toBeEnabled();await page.getByRole('button',{name:'Next page'}).click();expect(new URL(page.url()).searchParams.get('page')).toBe('2');
    const data=await demoData(page),missing=data.trends.find(t=>t.analysis===null)!;
    await page.goto(`/admin/trends/${missing.id}`);await expect(page.getByRole('heading',{name:'Analysis unavailable'})).toBeVisible();await expect(page.getByText('Not available',{exact:true}).first()).toBeVisible();
    await page.goto('/admin/items?topic=unassigned');await expect(page.locator('tbody tr')).toHaveCount(3);
    const news=data.items.find(i=>i.source==='news')!;await page.goto(`/admin/items/${news.id}`);await expect(page.getByRole('heading',{name:'Metrics unavailable'})).toBeVisible();
    await page.goto('/admin/trends?q=does-not-exist');await expect(page.getByRole('heading',{name:'No matching trends'})).toBeVisible();
  });

  test('edits source-specific demo targets and completes a simulated scraper run',async({page})=>{
    await page.goto('/admin/scrapers/threads?section=seeds');await page.getByRole('button',{name:'Add seed',exact:true}).click();
    await page.getByLabel('Profile handle').fill('@BROWSER_DEMO');await page.getByLabel('Display name').fill('Browser seed');await page.getByRole('button',{name:'Add seed',exact:true}).last().click();
    await expect(page.getByRole('dialog')).not.toBeVisible();await expect(page.getByText('Browser seed',{exact:true})).toBeVisible();
    const disable=page.getByRole('button',{name:'Disable Browser seed',exact:true});
    await expect(disable).toHaveCSS('color','rgb(185, 28, 28)');
    await disable.click();
    const enable=page.getByRole('button',{name:'Enable Browser seed',exact:true});
    await expect(enable).toBeVisible();
    await expect(enable).toHaveCSS('color','rgb(22, 101, 52)');
    await page.locator('section.panel').filter({has:page.getByRole('heading',{name:'Seed channels',exact:true})}).screenshot({path:'test-results/seed-action-colors.png'});
    await page.goto('/admin/scrapers/threads?section=keywords');await page.getByRole('button',{name:'Add keyword',exact:true}).click();await page.getByLabel('Keyword',{exact:true}).fill('  BROWSER   QUERY ');await page.getByRole('button',{name:'Add keyword',exact:true}).last().click();await expect(page.getByText('browser query',{exact:true})).toBeVisible();
    await page.goto('/admin/scrapers/news?section=keywords');await expect(page.getByRole('heading',{name:'News does not support keywords'})).toBeVisible();
    await page.getByRole('button',{name:'Run now'}).click();await page.getByRole('button',{name:'Simulate run',exact:true}).click();await expect(page).toHaveURL(/\/admin\/scrapers\/runs\//);await expect(page.getByText('Completed',{exact:true}).first()).toBeVisible({timeout:12000});
    await page.goto('/admin/scrapers/runs?status=UNKNOWN');await expect(page.locator('tbody tr')).toHaveCount(4);
  });

  test('separates topics into Events, General, and Noise tabs with human category review',async({page})=>{
    await page.goto('/admin/topics');const data=await demoData(page);const flagged=data.topics.find(t=>t.analysis?.flagged)!;
    const general=data.topics.find(t=>t.analysis?.scope==='GENERAL'&&!t.analysis?.flagged)!;
    await expect(page.getByRole('tab',{name:/^Events/})).toHaveAttribute('aria-selected','true');
    await page.getByRole('tab',{name:/^Noise/}).click();
    await expect(page.getByRole('link',{name:flagged.analysis!.name!,exact:true})).toBeVisible();
    await page.getByRole('tab',{name:/^General/}).click();
    await expect(page.getByRole('link',{name:general.analysis!.name!,exact:true})).toBeVisible();
    await page.getByRole('button',{name:`Reclassify ${general.analysis!.name!}`}).click();
    await expect(page.getByRole('dialog')).toBeVisible();
    await page.getByRole('radio',{name:/^Event/}).check();
    await page.getByRole('button',{name:'Save category',exact:true}).click();
    await expect(page.getByRole('dialog')).not.toBeVisible();
    await expect(page.getByRole('link',{name:general.analysis!.name!,exact:true})).toHaveCount(0);
    await page.getByRole('tab',{name:/^Events/}).click();
    await expect(page.getByRole('link',{name:general.analysis!.name!,exact:true})).toBeVisible();
    await page.goto(`/admin/topics/${general.id}`);await expect(page.getByRole('heading',{level:1})).toContainText(general.analysis!.name!);
    await expect(page.getByText(/Human override/)).toBeVisible();
    await page.getByRole('button',{name:'Reclassify',exact:true}).click();
    await expect(page.getByRole('dialog')).toBeVisible();
    await page.getByRole('button',{name:'Reset to LLM',exact:true}).click();
    await expect(page.getByRole('dialog')).not.toBeVisible();
    await expect(page.getByText('Classified by LLM')).toBeVisible();
    await page.goto(`/admin/topics/${flagged.id}`);await expect(page.getByText(flagged.analysis!.summary!)).toBeVisible();await expect(page.getByRole('heading',{name:'Key points'})).toBeVisible();
  });
  test('links topics to their open trend and trends back to their topic',async({page})=>{
    await page.goto('/admin/topics');await expect(page.getByRole('columnheader',{name:'Assessment'})).toHaveCount(0);await expect(page.getByRole('columnheader',{name:'Quality',exact:true})).toBeVisible();await expect(page.getByRole('columnheader',{name:'Trend',exact:true})).toBeVisible();await expect(page.locator('tbody a.badge-link').first()).toBeVisible();
    const badge=page.locator('tbody a.badge-link').first();const trendHref=await badge.getAttribute('href');await badge.click();await expect(page).toHaveURL(new RegExp(`${trendHref}$`));
    await page.goto('/admin/topics?status=NONE');await expect(page.locator('tbody a.badge-link')).toHaveCount(0);
    await page.goto('/admin/trends');await expect(page.getByRole('columnheader',{name:'Trend score',exact:true})).toBeVisible();await expect(page.getByRole('columnheader',{name:'Surprise (z)',exact:true})).toHaveCount(0);
    await page.locator('tbody tr').first().locator('a.record-title').click();
    await expect(page).toHaveURL(/\/admin\/trends\//);await expect(page.getByRole('heading',{name:'Trend screening'})).toBeVisible();await expect(page.getByText('Unusual activity',{exact:true}).first()).toBeVisible();await expect(page.getByRole('heading',{name:'Assessment signals'})).toHaveCount(0);
    await expect(page.getByRole('heading',{name:'Key events'})).toBeVisible();await expect(page.getByRole('heading',{name:'Entities'})).toBeVisible();await expect(page.getByRole('heading',{name:'Suggested actions'})).toBeVisible();
    await page.goto('/admin/trends');const topicLink=page.locator('tbody .topic-link-cell a').first();const topicHref=await topicLink.getAttribute('href');await topicLink.click();await expect(page).toHaveURL(new RegExp(`${topicHref}$`));
    await expect(page.getByRole('heading',{name:'Trend screening'})).toBeVisible();await expect(page.getByText('Unusual activity (z)',{exact:true})).toBeVisible();await expect(page.getByText('Unusual attention').or(page.getByText('Usual activity')).or(page.getByText('Not enough history')).first()).toBeVisible();
  });

  test('evaluates trends at a chosen time and runs the processing stage',async({page})=>{
    await page.goto('/admin/pipeline');await page.getByRole('button',{name:'Evaluate at…'}).click();
    const now=new Date(Date.now()-5*60_000),local=new Date(now.getTime()-now.getTimezoneOffset()*60_000).toISOString().slice(0,16);
    await page.getByLabel('Evaluation time T').fill(local);await page.getByRole('button',{name:'Start evaluation'}).click();
    await expect(page).toHaveURL(/\/admin\/processing\/runs\//);await expect(page.getByRole('heading',{level:1})).toContainText('Evaluate');
    await expect(page.locator('.ci-step').filter({hasText:'Evaluate trends'})).toContainText('Completed',{timeout:30000});
    await expect(page.locator('.ci-step').filter({hasText:'Analyze trends'})).toContainText('Completed',{timeout:30000});
    await page.goto('/admin/trends');await expect(page.getByRole('heading',{level:1,name:'Trends'})).toBeVisible();await expect(page.locator('tbody tr').first()).toBeVisible();
  });

  test('runs a pipeline: pause at the step boundary, resume, cancel, retry and open documents',async({page})=>{
    await page.goto('/admin/pipeline');await expect(page.getByRole('heading',{level:1,name:'Processing runs'})).toBeVisible();
    await expect(page.locator('.backlog-line')).toContainText(/[1-9][\d,.]* events? waiting in Kafka/);
    await page.getByRole('link',{name:'Kafka input'}).first().click();await expect(page).toHaveURL(/\/admin\/processing\/kafka$/);
    await expect(page.getByRole('heading',{name:'Kafka backlog'})).toBeVisible();await expect(page.locator('.detail-pair').filter({hasText:'Pending events'})).toContainText(/[1-9]/);
    await expect(page.getByRole('heading',{name:'Kafka read point'})).toBeVisible();await page.goto('/admin/processing');
    await page.getByRole('button',{name:'Run ingest'}).click();await expect(page).toHaveURL(/\/admin\/processing\/runs\//);
    await expect(page.getByRole('region',{name:'Processing',exact:true})).toContainText('Cluster documents');
    await page.getByRole('button',{name:'Pause after this step'}).click();
    await expect(page.getByRole('button',{name:'Resume'})).toBeVisible({timeout:10000});
    await expect(page.locator('.ci-step').filter({hasText:'Seal input'})).toContainText('Completed');
    await expect(page.locator('.ci-step').filter({hasText:'Store observations'})).toContainText('Pending');
    await page.getByRole('button',{name:'Resume'}).click();
    await expect(page.locator('.ci-step').filter({hasText:'Store observations'})).toContainText('Running');
    await page.getByRole('button',{name:'Cancel run'}).click();await page.getByRole('button',{name:'Confirm cancellation'}).click();
    await expect(page.getByRole('heading',{level:1})).toBeVisible();await expect(page.locator('.page-heading,.stats-grid,main').first()).toBeVisible();
    await expect(page.locator('.ci-step').filter({hasText:'Store observations'})).toContainText('Cancelled',{timeout:10000});
    await page.goto('/admin/pipeline?status=FAILED');await page.locator('tbody .record-row .record-title').first().click();
    await page.locator('.ci-step').filter({hasText:'Build documents'}).click();await expect(page).toHaveURL(/step=BUILD_DOCUMENTS/);await expect(page.locator('.log-viewer')).toBeVisible();await page.getByRole('tab',{name:/Attempts/}).click();await expect(page.locator('tbody').last()).toContainText('STEP_FAILED');
    await page.getByRole('button',{name:'Retry failed step'}).click();
    await expect(page.locator('.run-nav-step').filter({hasText:'Build documents'})).toContainText('Completed',{timeout:10000});
    await page.getByRole('button',{name:'Summary'}).click();await expect(page.getByRole('link',{name:'Documents built by this run'})).toBeVisible();
    await page.goto('/admin/pipeline/documents');const first=page.locator('tbody .record-row').first();await first.locator('.record-title').click();
    await expect(page.getByRole('heading',{name:'Text provenance'})).toBeVisible();
    await page.goto('/admin/processor');await expect(page).toHaveURL(/\/admin\/processing$/);
  });

  test('supports theme, mobile keyboard navigation and scoped reset',async({page})=>{
    await page.goto('/admin/insights');await page.getByRole('button',{name:'Switch to dark mode'}).click();await expect(page.locator('html')).toHaveAttribute('data-theme','dark');await page.reload();await expect(page.locator('html')).toHaveAttribute('data-theme','dark');
    await page.setViewportSize({width:390,height:844});await page.getByRole('button',{name:'Open menu'}).click();await expect(page.getByRole('dialog')).toBeVisible();await page.keyboard.press('Escape');await expect(page.getByRole('dialog')).not.toBeVisible();
    await expect(page.getByRole('button',{name:'Open menu'})).toBeFocused();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBe(true);
    await page.screenshot({path:'test-results/mobile-overview.png',fullPage:true});
    await page.goto('/admin/system');const before=(await demoData(page)).topics[0].id;await page.getByRole('button',{name:'Reset data demo',exact:true}).click();await page.getByRole('button',{name:'Reset demo',exact:true}).click();expect((await demoData(page)).topics[0].id).not.toBe(before);
    await page.setViewportSize({width:1512,height:1040});await page.goto('/admin/insights');await page.getByRole('button',{name:'Switch to light mode'}).click();await page.screenshot({path:'test-results/desktop-overview.png',fullPage:true});
    await page.goto('/admin');await expect(page.getByRole('heading',{level:1,name:'Overview',exact:true})).toBeVisible();await page.screenshot({path:'test-results/admin-overview.png',fullPage:true});
  });

  test('keeps one operator sidebar under /admin and redirects old links',async({page})=>{
    await page.goto('/');await expect(page).toHaveURL(/\/admin$/);
    const nav=page.getByRole('navigation',{name:'Navigation'});
    for(const label of ['Insights','Topics','Trends','Items','Scrapers','Keyword proposals','Runs','Documents','Configuration','Settings'])await expect(nav.getByRole('link',{name:label,exact:true})).toBeVisible();
    await expect(page.getByRole('navigation',{name:'Workspace'})).toHaveCount(0);
    await page.goto('/user/overview');await expect(page).toHaveURL(/\/admin\/insights$/);
    await page.goto('/user/topics?tab=noise');await expect(page).toHaveURL(/\/admin\/topics\?tab=noise$/);
    await page.goto('/admin/overview');await expect(page).toHaveURL(/\/admin$/);
    await page.goto('/admin/processing');await expect(page.getByRole('region',{name:'Automatic ingest'})).toContainText('switch to live data');
    await expect(page.getByRole('columnheader',{name:'Kind'})).toBeVisible();
  });
});

test.describe('live failure boundaries',()=>{
  test('shows published output alongside a failed poll',async({page})=>{
    await page.addInitScript(()=>localStorage.setItem('thesis.dashboard.mode','hybrid'));
    const id='019a0000-0000-7000-8000-000000000090';
    await page.route(`**/api/v1/admin/scrapers/runs/${id}`,route=>route.fulfill({json:{success:true,data:{id,command_id:id,scraper_poll_id:id,source:'threads',target_scope:'KEYWORDS',trigger:'MANUAL',status:'FAILED',health_status:'DEGRADED',config_revision:1,requested_at:'2026-11-02T01:00:00Z',started_at:'2026-11-02T01:00:00Z',finished_at:'2026-11-02T01:01:00Z',counts:{targets_requested:2,targets_failed:1,items_published:7},error:{code:'SCRAPER_EXECUTION_FAILED',message:'The scraper could not finish the poll.'}},meta:{}}}));
    await page.goto(`/admin/runs/${id}`);
    await expect(page.getByText('Failed',{exact:true})).toBeVisible();
    await expect(page.getByText('Degraded',{exact:true})).toBeVisible();
    await expect(page.getByText('7',{exact:true})).toBeVisible();
    await expect(page.getByText('Keywords only',{exact:true})).toBeVisible();
    await expect(page.getByText('This run stopped early. The confirmed published items remain in Kafka.')).toBeVisible();
    await page.screenshot({path:'test-results/failed-poll-progress.png',fullPage:true});
  });
  test('reads runtime values from the backend and sends only explicit overrides',async({page})=>{
    await page.addInitScript(()=>localStorage.setItem('thesis.dashboard.mode','hybrid'));
    let writes=0;
    const config={source:'news',is_enabled:true,schedule:{is_enabled:false,timezone:'Asia/Ho_Chi_Minh',anchor_time:'06:00',interval_minutes:30},runtime_overrides:{worker_count:9},revision:8,created_at:'2026-11-01T00:00:00Z',updated_at:'2026-11-01T00:00:00Z'};
    await page.route('**/api/v1/admin/scrapers/news/config',route=>{
      if(route.request().method()==='PUT'){
        writes++;const body=route.request().postDataJSON();expect(body.expected_revision).toBe(config.revision);expect(body.runtime_overrides).toEqual({worker_count:10});
        config.runtime_overrides=body.runtime_overrides;config.revision++;
      }
      return route.fulfill({json:{success:true,data:config,meta:{}}});
    });
    await page.route('**/api/v1/admin/scrapers/news/runtime-config',route=>route.fulfill({json:{success:true,data:{source:'news',defaults:{request_timeout_seconds:7,worker_count:17,item_limit_per_feed:0},observed_at:'2026-11-01T00:01:00Z'},meta:{}}}));
    await page.goto('/admin/scrapers/news');
    await expect(page.getByText('Default 17 · saved 9',{exact:true})).toBeVisible();
    await expect(page.getByLabel('Request timeout (seconds)')).toHaveAttribute('placeholder','7');
    await expect(page.getByRole('button',{name:'Save configuration'})).toBeDisabled();expect(writes).toBe(0);
    await page.getByLabel('Worker count').fill('10');await page.getByRole('button',{name:'Save configuration'}).click();
    await expect(page.getByRole('button',{name:'Save configuration'})).toBeDisabled();expect(writes).toBe(1);
  });
  test('updates an active run from server events and never polls',async({page})=>{
    await page.addInitScript(()=>localStorage.setItem('thesis.dashboard.mode','hybrid'));
    let calls=0,announce=false;
    const id='019a0000-0000-7000-8000-000000000001';
    await page.route(`**/api/v1/admin/scrapers/runs/${id}`,route=>{calls++;return route.fulfill({json:{success:true,data:{id,command_id:id,scraper_poll_id:id,source:'news',trigger:'MANUAL',status:'RUNNING',health_status:null,config_revision:1,requested_at:'2026-11-01T01:00:00Z',started_at:'2026-11-01T01:00:00Z',finished_at:null,counts:{targets_requested:1,targets_failed:0,items_published:calls},error:null},meta:{}}});});
    // A long retry keeps EventSource from reconnecting during the test; the delay lets the first read finish first.
    await page.route('**/api/v1/admin/events',async route=>{await new Promise(resolve=>setTimeout(resolve,1500));
      const events=['data: {"type":"ready"}',...(announce?[`data: {"type":"scraper.run","id":"${id}","source":"news","status":"RUNNING"}`]:[])];
      return route.fulfill({status:200,headers:{'Content-Type':'text/event-stream','Cache-Control':'no-cache'},body:`retry: 600000\n\n${events.join('\n\n')}\n\n`});});
    await page.goto(`/admin/scrapers/runs/${id}`);await expect(page.getByText('Running',{exact:true})).toBeVisible();
    await page.waitForTimeout(2000);
    const quiet=calls;await page.waitForTimeout(3000);expect(calls).toBe(quiet);
    announce=true;await page.reload();await expect(page.getByText('Running',{exact:true})).toBeVisible();
    const before=calls;await expect.poll(()=>calls,{timeout:6000}).toBeGreaterThan(before);
  });
  test('keeps backend failure visible without substituting demo summaries',async({page})=>{
    await page.addInitScript(()=>localStorage.setItem('thesis.dashboard.mode','hybrid'));
    await page.route('**/api/v1/admin/scrapers',route=>route.fulfill({status:503,json:{success:false,error:{code:'DATABASE_UNAVAILABLE',message:'Database unavailable',request_id:'browser-failure'}}}));
    await page.goto('/admin/scrapers');const failure=page.getByRole('alert').filter({hasText:'DATABASE_UNAVAILABLE'});await expect(failure).toBeVisible();await expect(failure).toContainText('browser-failure');await expect(page.locator('.scraper-card')).toHaveCount(0);
  });
  test('shows an unconfigured source and handles non-JSON backend responses',async({page})=>{
    await page.addInitScript(()=>localStorage.setItem('thesis.dashboard.mode','hybrid'));
    await page.route('**/api/v1/admin/scrapers/news/config',route=>route.fulfill({status:404,json:{success:false,error:{code:'SCRAPER_NOT_FOUND',message:'Missing configuration'}}}));
    await page.goto('/admin/scrapers/news');await expect(page.getByRole('heading',{name:'Not configured'})).toBeVisible();await expect(page.getByRole('button',{name:'Run now'})).toBeDisabled();
    await page.route('**/api/v1/admin/scrapers',route=>route.fulfill({status:502,contentType:'text/html',body:'<html>Bad gateway</html>'}));await page.goto('/admin/scrapers');await expect(page.getByRole('alert').filter({hasText:'INVALID_RESPONSE'}).first()).toBeVisible();
  });
});
