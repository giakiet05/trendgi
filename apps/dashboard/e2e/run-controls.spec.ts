import { test, expect } from '@playwright/test';
import type { ScraperRun } from '../src/data/contracts';

/** Exercise control acknowledgment and confirmation in a real browser with isolated HTTP doubles. */
test('pause, resume and cancel display server acknowledgment without optimistic completion', async ({page}) => {
  await page.addInitScript(() => localStorage.setItem('thesis.dashboard.mode','hybrid'));
  const id = '019a0000-0000-7000-8000-000000000001';
  let run: ScraperRun = {id,command_id:id,scraper_poll_id:id,source:'threads',trigger:'MANUAL',target_scope:'ALL',status:'RUNNING',health_status:null,config_revision:1,control_revision:0,acknowledged_control_revision:0,requested_at:new Date().toISOString(),started_at:new Date().toISOString(),finished_at:null,counts:{targets_requested:2,targets_failed:0,items_published:7},error:null};
  const actions: string[] = [];
  await page.route('**/api/v1/admin/scrapers/runs/**', async route => {
    const request = route.request(), action = request.url().split('/').at(-1)!;
    if (request.url().includes('/logs')) { await route.fulfill({status:200,json:{success:true,data:{items:[],next:''}}}); return; }
    if (request.method() === 'POST') {
      expect(request.postDataJSON()).toEqual({expected_control_revision:run.control_revision});
      actions.push(action);
      run = {...run,control_revision:(run.control_revision || 0)+1,status:action==='pause'?'PAUSE_REQUESTED':action==='resume'?'RESUME_REQUESTED':'CANCEL_REQUESTED'};
    }
    await route.fulfill({status:request.method()==='POST'?202:200,json:{success:true,data:run}});
  });
  await page.goto(`/admin/runs/${id}`);
  await page.getByRole('button',{name:'Pause run'}).click();
  await expect(page.getByText('The request is pending.',{exact:false})).toBeVisible();
  await expect(page.getByRole('button',{name:'Resume run'})).toHaveCount(0);
  run = {...run,status:'PAUSED',acknowledged_control_revision:1};
  await page.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(page.getByRole('button',{name:'Resume run'})).toBeVisible();
  await page.getByRole('button',{name:'Resume run'}).click();
  await expect(page.getByRole('button',{name:'Resume run'})).toHaveCount(0);
  run = {...run,status:'RUNNING',acknowledged_control_revision:2};
  await page.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(page.getByRole('button',{name:'Pause run'})).toBeVisible();
  await page.getByRole('button',{name:'Cancel run'}).click();
  expect(actions).toEqual(['pause','resume']);
  await page.getByRole('button',{name:'Confirm cancellation'}).click();
  await expect(page.getByRole('button',{name:'Cancel run',exact:true})).toHaveCount(0);
  run = {...run,status:'CANCELLED',acknowledged_control_revision:3,finished_at:new Date().toISOString()};
  await page.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(page.getByText('Cancelled',{exact:true})).toBeVisible();
  expect(run.counts.items_published).toBe(7);
  expect(actions).toEqual(['pause','resume','cancel']);
});
