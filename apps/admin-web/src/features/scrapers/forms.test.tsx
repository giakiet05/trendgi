import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router';
import type { ReactNode } from 'react';
import { AppProviders, queryClient } from '../../app/context';
import { demoSnapshot, resetDemo, updateDemo } from '../../data/demo-store';
import { SeedForm, KeywordForm } from './target-forms';
import { ConfigForm } from './config-form';
import { RunButton } from './run-button';
import { scraperApi } from '../../data/scraper-api';
import { ApiError } from '../../data/client';

/** Mount a fresh demo editing session using production provider wiring. */
function mount(children:ReactNode) {return render(<AppProviders><MemoryRouter>{children}</MemoryRouter></AppProviders>);}

beforeEach(()=>{queryClient.clear();localStorage.clear();localStorage.setItem('thesis.dashboard.mode','demo');resetDemo();});

describe('source-specific forms',()=>{
  it.each(['threads','tiktok'] as const)('saves a normalized %s handle without channel metadata',async source=>{const done=vi.fn(),user=userEvent.setup();mount(<SeedForm source={source} done={done}/>);await user.type(screen.getByLabelText('Profile handle'),'@NEW_CHANNEL');await user.type(screen.getByLabelText('Display name'),'New channel');await user.click(screen.getByRole('button',{name:'Add seed'}));await waitFor(()=>expect(done).toHaveBeenCalled());const seed=demoSnapshot().seeds.find(s=>s.source===source&&s.target_key==='new_channel');expect(seed?.channel_config).toBeNull();});
  it('provides YouTube fields and rejects a malformed channel ID',async()=>{const done=vi.fn(),user=userEvent.setup();mount(<SeedForm source="youtube" done={done}/>);await user.type(screen.getByLabelText('YouTube channel ID'),'invalid');await user.type(screen.getByLabelText('Display name'),'YouTube demo');await user.click(screen.getByRole('button',{name:'Add seed'}));expect(await screen.findByRole('alert')).toHaveTextContent(/channel ID/i);expect(done).not.toHaveBeenCalled();await user.clear(screen.getByLabelText('YouTube channel ID'));await user.type(screen.getByLabelText('YouTube channel ID'),'UC'+'x'.repeat(22));await user.type(screen.getByLabelText('Group (optional)'),'news');await user.click(screen.getByRole('button',{name:'Add seed'}));await waitFor(()=>expect(done).toHaveBeenCalled());expect(demoSnapshot().seeds.find(s=>s.target_key==='UC'+'x'.repeat(22))?.channel_config).toEqual({group:'news'});});
  it('saves a pasted Facebook Group link as groups/<id>',async()=>{const done=vi.fn(),user=userEvent.setup();mount(<SeedForm source="facebook" done={done}/>);await user.type(screen.getByLabelText('Page or Group'),'https://www.facebook.com/groups/1179298712550391/?ref=share');await user.type(screen.getByLabelText('Display name'),'Giá vàng hôm nay');await user.click(screen.getByRole('button',{name:'Add seed'}));await waitFor(()=>expect(done).toHaveBeenCalled());expect(demoSnapshot().seeds.find(s=>s.source==='facebook'&&s.target_key==='groups/1179298712550391')?.channel_config).toBeNull();});
  it('requires complete News publisher and RSS configuration',async()=>{const done=vi.fn(),user=userEvent.setup();mount(<SeedForm source="news" done={done}/>);await user.type(screen.getByLabelText('Publisher key'),'CUSTOM_NEWS');await user.type(screen.getByLabelText('Display name'),'Custom News');await user.type(screen.getByLabelText('Publisher ID'),'example.org');await user.type(screen.getByLabelText('RSS feed URLs'),'https://example.org/rss');await user.click(screen.getByRole('button',{name:'Add seed'}));await waitFor(()=>expect(done).toHaveBeenCalled());expect(demoSnapshot().seeds.find(s=>s.target_key==='custom_news')?.channel_config?.feed_urls).toEqual(['https://example.org/rss']);});
  it('retains Topic provenance after editing a keyword',async()=>{const original=demoSnapshot().keywords.find(k=>k.origin.type==='TOPIC')!,done=vi.fn(),user=userEvent.setup();mount(<KeywordForm source={original.source} keyword={original} done={done}/>);await user.clear(screen.getByLabelText('Keyword'));await user.type(screen.getByLabelText('Keyword'),'NEW  TOPIC');await user.click(screen.getByRole('button',{name:'Save keyword'}));await waitFor(()=>expect(done).toHaveBeenCalled());const saved=demoSnapshot().keywords.find(k=>k.id===original.id);expect(saved?.query).toBe('new topic');expect(saved?.origin).toEqual(original.origin);});
});

describe('config editing',()=>{
  it('saves the schedule target scope with the schedule card and offers News no keyword scope',async()=>{
    const user=userEvent.setup();
    const {unmount}=mount(<ConfigForm config={structuredClone(demoSnapshot().configs.find(c=>c.source==='threads')!)}/>);
    await user.selectOptions(screen.getByLabelText('Collect targets'),'KEYWORDS');
    await user.click(screen.getByRole('button',{name:'Save schedule'}));
    await waitFor(()=>expect(demoSnapshot().configs.find(c=>c.source==='threads')?.schedule.target_scope).toBe('KEYWORDS'));
    unmount();
    mount(<ConfigForm config={structuredClone(demoSnapshot().configs.find(c=>c.source==='news')!)}/>);
    expect(screen.queryByLabelText('Collect targets')).not.toBeInTheDocument();
    expect(screen.getByText(/Keyword collection is unavailable/)).toBeInTheDocument();
  });
  it('saves collection off explicitly and restores inheritance without losing false',async()=>{
    const user=userEvent.setup(),config=structuredClone(demoSnapshot().configs.find(c=>c.source==='youtube')!);
    mount(<ConfigForm config={config}/>);
    await user.selectOptions(screen.getByLabelText('Download images'),'false');
    await user.selectOptions(screen.getByLabelText('Fetch video transcripts'),'false');
    await user.click(screen.getByRole('button',{name:'Save parameters'}));
    await waitFor(()=>expect(demoSnapshot().configs.find(c=>c.source==='youtube')?.runtime_overrides).toEqual({download_images:false,fetch_transcript:false}));
    expect(screen.getByLabelText('Download images')).toHaveValue('false');
    await user.selectOptions(screen.getByLabelText('Download images'),'');
    await user.selectOptions(screen.getByLabelText('Fetch video transcripts'),'');
    await user.click(screen.getByRole('button',{name:'Save parameters'}));
    await waitFor(()=>expect(demoSnapshot().configs.find(c=>c.source==='youtube')?.runtime_overrides).toBeNull());
  });
  it('disables unchanged saves and resets parameters without writing',async()=>{
    const user=userEvent.setup(),original=structuredClone(demoSnapshot().configs[0]);
    mount(<ConfigForm config={original}/>);
    const save=screen.getByRole('button',{name:'Save parameters'}),limit=screen.getByLabelText('Items per seed');
    expect(save).toBeDisabled();
    await waitFor(()=>expect(limit).toHaveAttribute('placeholder','100'));
    await user.type(limit,'200');expect(save).toBeEnabled();
    await user.click(screen.getByRole('button',{name:'Reset changes'}));
    expect(limit).toHaveValue(null);expect(save).toBeDisabled();
    expect(demoSnapshot().configs[0]).toEqual(original);
    await user.type(limit,'0100');await user.clear(limit);expect(save).toBeDisabled();
  });
  it('shows schedule Save and Cancel only after a change and cancels without writing',async()=>{
    const user=userEvent.setup(),original=structuredClone(demoSnapshot().configs[0]);
    mount(<ConfigForm config={original}/>);
    expect(screen.queryByRole('button',{name:'Save schedule'})).not.toBeInTheDocument();
    await user.clear(screen.getByLabelText('First run each day'));await user.type(screen.getByLabelText('First run each day'),'0130');
    expect(screen.getByRole('button',{name:'Save schedule'})).toBeVisible();
    await user.click(screen.getByRole('button',{name:'Cancel'}));
    expect(screen.queryByRole('button',{name:'Save schedule'})).not.toBeInTheDocument();
    expect(screen.getByLabelText('First run each day')).toHaveValue(original.schedule.anchor_time);
    expect(demoSnapshot().configs[0]).toEqual(original);
  });
  it('saves the schedule without the parameter draft and then saves the draft without a conflict',async()=>{
    const user=userEvent.setup(),original=structuredClone(demoSnapshot().configs[0]);
    mount(<ConfigForm config={original}/>);
    await user.type(screen.getByLabelText('Items per seed'),'200');
    await user.clear(screen.getByLabelText('First run each day'));await user.type(screen.getByLabelText('First run each day'),'0130');
    await user.click(screen.getByRole('button',{name:'Save schedule'}));
    await waitFor(()=>expect(demoSnapshot().configs[0].schedule.anchor_time).toBe('01:30'));
    expect(demoSnapshot().configs[0].runtime_overrides).toEqual(original.runtime_overrides);
    expect(demoSnapshot().configs[0].revision).toBe(original.revision+1);
    expect(screen.getByLabelText('Items per seed')).toHaveValue(200);
    await user.click(screen.getByRole('button',{name:'Save parameters'}));
    await waitFor(()=>expect(demoSnapshot().configs[0].revision).toBe(original.revision+2));
    expect(demoSnapshot().configs[0].runtime_overrides).toEqual({seed_item_limit:200});
    expect(demoSnapshot().configs[0].schedule.anchor_time).toBe('01:30');
  });
  it('saves the schedule and scraper switches on click',async()=>{
    const user=userEvent.setup(),original=structuredClone(demoSnapshot().configs[0]);
    mount(<ConfigForm config={original}/>);
    await user.click(screen.getByRole('switch',{name:'Collection schedule on'}));
    await waitFor(()=>expect(demoSnapshot().configs[0].schedule.is_enabled).toBe(!original.schedule.is_enabled));
    await waitFor(()=>expect(screen.getByRole('switch',{name:'Enable scraper'})).toBeEnabled());
    await user.click(screen.getByRole('switch',{name:'Enable scraper'}));
    await waitFor(()=>expect(demoSnapshot().configs[0].is_enabled).toBe(!original.is_enabled));
    expect(demoSnapshot().configs[0].revision).toBe(original.revision+2);
    expect(demoSnapshot().configs[0].schedule.is_enabled).toBe(!original.schedule.is_enabled);
  });
  it('keeps Clear overrides distinct from resetting the saved draft',async()=>{
    const user=userEvent.setup();updateDemo(s=>{s.configs[0].runtime_overrides={seed_item_limit:200};});
    mount(<ConfigForm config={structuredClone(demoSnapshot().configs[0])}/>);
    await waitFor(()=>expect(screen.getByLabelText('Items per seed')).toHaveAccessibleDescription('Default 100 · saved 200'));
    await user.click(screen.getByRole('button',{name:'Clear overrides'}));expect(screen.getByLabelText('Items per seed')).toHaveValue(null);
    await user.click(screen.getByRole('button',{name:'Reset changes'}));expect(screen.getByLabelText('Items per seed')).toHaveValue(200);
    expect(screen.getByRole('button',{name:'Save parameters'})).toBeDisabled();
  });
  it('does not invent defaults after a scraper API failure',async()=>{
    vi.spyOn(scraperApi('demo'),'runtimeConfig').mockRejectedValueOnce(new ApiError('SCRAPER_UNAVAILABLE','Unavailable'));
    mount(<ConfigForm config={structuredClone(demoSnapshot().configs[0])}/>);
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not read scraper defaults');
    expect(screen.getByRole('alert')).toHaveTextContent('SCRAPER_UNAVAILABLE');
    expect(screen.getByLabelText('Items per seed')).toHaveAttribute('placeholder','Unavailable');
  });
  it('keeps omitted overrides null and stores an explicit zero delay',async()=>{const user=userEvent.setup();mount(<ConfigForm config={structuredClone(demoSnapshot().configs[0])}/>);await user.type(screen.getByLabelText('Target delay (seconds)'),'0');await user.click(screen.getByRole('button',{name:'Save parameters'}));expect(await screen.findByText('Saved revision 2.')).toBeVisible();expect(demoSnapshot().configs[0].runtime_overrides).toEqual({target_delay_seconds:0});});
  it('keeps the unsaved draft when reconciling a revision conflict',async()=>{const user=userEvent.setup();mount(<ConfigForm config={structuredClone(demoSnapshot().configs[0])}/>);const limit=screen.getByLabelText('Items per seed');await user.type(limit,'45');act(()=>updateDemo(s=>{s.configs[0].revision++;}));await user.click(screen.getByRole('button',{name:'Save parameters'}));expect(await screen.findByRole('alert')).toHaveTextContent('CONFIG_REVISION_CONFLICT');expect(limit).toHaveValue(45);await user.click(screen.getByRole('button',{name:'Load latest configuration'}));await user.click(await screen.findByRole('button',{name:'Keep draft and use latest revision'}));expect(limit).toHaveValue(45);await user.click(screen.getByRole('button',{name:'Save parameters'}));await waitFor(()=>expect(demoSnapshot().configs[0].revision).toBe(3));expect(demoSnapshot().configs[0].runtime_overrides).toEqual({seed_item_limit:45});});
});

describe('manual command idempotency',()=>{
  it('keeps separate retry keys for each selected target scope',async()=>{
    localStorage.setItem('thesis.dashboard.mode','hybrid');
    const fetchMock=vi.fn().mockRejectedValue(new TypeError('offline'));vi.stubGlobal('fetch',fetchMock);
    const user=userEvent.setup();mount(<RunButton source="threads"/>);
    await user.click(screen.getByRole('button',{name:'Run now'}));
    await user.click(screen.getByRole('button',{name:'Confirm run'}));await screen.findByRole('alert');
    await user.selectOptions(screen.getByLabelText('Collect targets'),'KEYWORDS');
    await user.click(screen.getByRole('button',{name:'Confirm run'}));await screen.findByRole('alert');
    await user.selectOptions(screen.getByLabelText('Collect targets'),'ALL');
    await user.click(screen.getByRole('button',{name:'Confirm run'}));await screen.findByRole('alert');
    await waitFor(()=>expect(fetchMock).toHaveBeenCalledTimes(3));
    expect(fetchMock.mock.calls.map(call=>call[0])).toEqual(['/api/v1/admin/scrapers/threads/runs','/api/v1/admin/scrapers/threads/runs/keywords','/api/v1/admin/scrapers/threads/runs']);
    const keys=fetchMock.mock.calls.map(call=>call[1].headers['Idempotency-Key']);
    expect(keys[0]).toBe(keys[2]);expect(keys[0]).not.toBe(keys[1]);
  });
  it('offers only seed collection for News',async()=>{
    const user=userEvent.setup();mount(<RunButton source="news"/>);
    await user.click(screen.getByRole('button',{name:'Run now'}));
    expect(screen.queryByLabelText('Collect targets')).not.toBeInTheDocument();
    expect(screen.getByText(/Keyword collection is unavailable/)).toBeVisible();
  });
  it('retains the same UUIDv7 after an uncertain network submission',async()=>{localStorage.setItem('thesis.dashboard.mode','hybrid');const fetchMock=vi.fn().mockRejectedValue(new TypeError('offline'));vi.stubGlobal('fetch',fetchMock);const user=userEvent.setup();mount(<RunButton source="news"/>);await user.click(screen.getByRole('button',{name:'Run now'}));await user.click(screen.getByRole('button',{name:'Confirm run'}));await screen.findByRole('alert');await user.click(screen.getByRole('button',{name:'Check command again'}));await waitFor(()=>expect(fetchMock).toHaveBeenCalledTimes(2));const first=fetchMock.mock.calls[0][1].headers['Idempotency-Key'],second=fetchMock.mock.calls[1][1].headers['Idempotency-Key'];expect(first).toBe(second);expect(first).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);});
});
