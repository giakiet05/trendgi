import { describe, expect, it } from 'vitest';
import { ago, bytes, date, day, elapsed, excerpt, inPeriod, itemTitle, number, pageNumber, percent, safeLink, workedTime } from './format';
import { facebookTargetKey, isFacebookGroup, normalizeKeyword, parseOverrides, validateSchedule, validateSeed } from './validation';

describe('observed values and timestamps',()=>{
  it('includes the year and handles the Vietnam New Year boundary',()=>{expect(date('2026-12-31T17:00:00Z')).toBe('01/01/2027, 00:00');expect(date('2026-12-31T16:59:00Z')).toBe('31/12/2026, 23:59');});
  it('uses English numeric formatting without changing the displayed timezone',()=>{expect(number(1234.5)).toBe('1,234.5');expect(date('2026-11-01T00:00:00Z')).toContain('01/11/2026');});
  it('keeps unavailable values distinct from observed zero',()=>{expect(number(null)).toBe('Not available');expect(number(0)).toBe('0');expect(percent(null)).toBe('Not available');expect(percent(0)).toBe('0%');});
  it('uses Vietnam time rather than replacing publication time',()=>{expect(date(null)).toBe('Not available');expect(date('2026-11-01T00:00:00Z')).toContain('07:00');expect(date('bad')).toBe('Not available');});
  it('applies local calendar boundaries and excludes missing timestamps',()=>{expect(inPeriod('2026-10-31T17:00:00Z','2026-11-01','2026-11-01')).toBe(true);expect(inPeriod('2026-10-31T16:59:59Z','2026-11-01')).toBe(false);expect(inPeriod(null,'2026-11-01')).toBe(false);expect(inPeriod(null)).toBe(true);});
  it('bounds pagination and rejects unsafe evidence links',()=>{for(const value of ['0','-2','abc','1.5','Infinity'])expect(pageNumber(value)).toBe(1);expect(pageNumber('2')).toBe(2);expect(safeLink('javascript:alert(1)')).toBeUndefined();expect(safeLink('https://u:p@example.com')).toBeUndefined();expect(safeLink('https://example.com/post')).toBe('https://example.com/post');});
});

describe('source admission forms',()=>{
  it('omits blank overrides while retaining an explicit zero delay',()=>{expect(parseOverrides('threads',{seed_item_limit:'',target_delay_seconds:'0'})).toEqual({target_delay_seconds:0});expect(parseOverrides('news',{})).toBeNull();});
  it('preserves explicit collection flags and rejects unsupported or coerced booleans',()=>{
    expect(parseOverrides('youtube',{download_images:'false',fetch_transcript:'true'})).toEqual({download_images:false,fetch_transcript:true});
    expect(()=>parseOverrides('threads',{fetch_transcript:'false'})).toThrow();
    expect(()=>parseOverrides('news',{download_images:'false'})).toThrow();
    expect(()=>parseOverrides('youtube',{fetch_transcript:'1'})).toThrow();
  });
  it.each([['news',{worker_count:'0'}],['news',{item_limit_per_feed:'1.2'}],['threads',{seed_item_limit:'Infinity'}],['threads',{worker_count:'1'}],['tiktok',{target_delay_min_seconds:'4',target_delay_max_seconds:'2'}]] as const)('rejects unsupported or invalid %s overrides',(source,values)=>{expect(()=>parseOverrides(source,{...values})).toThrow();});
  it('accepts zero captcha reloads and rejects values out of range',()=>{
    expect(parseOverrides('tiktok',{captcha_reload_rounds:'0'})).toEqual({captcha_reload_rounds:0});
    for(const value of ['-1','11','1.5'])expect(()=>parseOverrides('tiktok',{captcha_reload_rounds:value})).toThrow();
    expect(()=>parseOverrides('threads',{captcha_reload_rounds:'1'})).toThrow();
  });
  it('requires valid schedule fields',()=>{const schedule={is_enabled:false,timezone:'Asia/Ho_Chi_Minh',anchor_time:'06:00',interval_minutes:30};expect(()=>validateSchedule(schedule)).not.toThrow();for(const delta of [{timezone:'Local'},{timezone:'not/a-zone'},{anchor_time:'25:00'},{interval_minutes:0}])expect(()=>validateSchedule({...schedule,...delta})).toThrow();});
  it('normalizes handles and requires platform-specific configuration',()=>{
    expect(validateSeed('threads',{target_key:' @EXAMPLE ',display_name:' Example ',is_active:true,channel_config:null}).target_key).toBe('example');
    expect(()=>validateSeed('youtube',{target_key:'example',display_name:'Example',is_active:true,channel_config:null})).toThrow();
    expect(()=>validateSeed('news',{target_key:'example',display_name:'Example',is_active:true,channel_config:null})).toThrow();
    expect(()=>validateSeed('news',{target_key:'example',display_name:'Example',is_active:true,channel_config:{publisher_id:'example.com',feed_urls:['http://example.com/rss']}})).toThrow();
    expect(()=>validateSeed('news',{target_key:'example',display_name:'Example',is_active:true,channel_config:{publisher_id:'example.com',feed_urls:['https://example.com/rss'],default_timezone:'Asia/Ho_Chi_Minh'}})).not.toThrow();
  });
  it('accepts Facebook Pages and public Groups, including pasted links',()=>{
    const seed=(target_key:string)=>validateSeed('facebook',{target_key,display_name:'Example',is_active:true,channel_config:null}).target_key;
    expect(seed(' @ThanhNien ')).toBe('thanhnien');
    expect(seed('https://www.facebook.com/thanhnien/')).toBe('thanhnien');
    expect(seed('Groups/Hong_Bien-HN')).toBe('groups/hong_bien-hn');
    expect(seed('https://www.facebook.com/groups/1179298712550391/posts/2606503123163269/?ref=share')).toBe('groups/1179298712550391');
    expect(seed('m.facebook.com/groups/1179298712550391')).toBe('groups/1179298712550391');
    for(const bad of ['groups/','page_name','https://www.facebook.com/a/b/c','https://example.com/groups/1'])expect(()=>seed(bad)).toThrow();
    expect(facebookTargetKey(' groups/ABC ')).toBe('groups/abc');
    expect(isFacebookGroup('groups/1')).toBe(true);expect(isFacebookGroup('thanhnien')).toBe(false);
  });
  it('normalizes Unicode keywords without altering content items',()=>{expect(normalizeKeyword('  ĐẾN\tVIỆT\nNAM ')).toBe('đến việt nam');expect(()=>normalizeKeyword(' ')).toThrow();expect(()=>normalizeKeyword('ế'.repeat(201))).toThrow();});
});

describe('post titles and excerpts', () => {
  it('prefers the own title and falls back to the opening of the text', () => {
    expect(itemTitle({ title: ' Giá vàng tăng ', text: 'ignored' })).toBe('Giá vàng tăng');
    expect(itemTitle({ title: null, text: 'Lực lượng   chức năng\nđã bắt giữ' })).toBe('Lực lượng chức năng đã bắt giữ');
    expect(itemTitle({ title: '', text: null })).toBe('Untitled post');
  });
  it('cuts long text at a word boundary and marks the cut', () => {
    const text = 'một '.repeat(40);
    const short = excerpt(text, 30);
    expect(short.endsWith('…')).toBe(true);
    expect(short.length).toBeLessThanOrEqual(31);
    expect(short).not.toContain('  ');
    expect(excerpt('ngắn', 30)).toBe('ngắn');
    expect(excerpt(undefined)).toBe('');
  });
  it('shows local calendar days as day/month', () => {
    expect(day('2026-11-04')).toBe('04/11');
    expect(day('invalid')).toBe('invalid');
  });
});

describe('relative and elapsed time', () => {
  const now = Date.parse('2026-11-13T12:00:00Z');
  it('describes recent instants coarsely and older ones by date', () => {
    expect(ago('2026-11-13T11:59:30Z', now)).toBe('just now');
    expect(ago('2026-11-13T11:15:00Z', now)).toBe('45 min ago');
    expect(ago('2026-11-13T09:00:00Z', now)).toBe('3 h ago');
    expect(ago('2026-11-12T10:00:00Z', now)).toBe('1 day ago');
    expect(ago('2026-11-10T12:00:00Z', now)).toBe('3 days ago');
    expect(ago('2026-10-01T00:00:00Z', now)).toBe(date('2026-10-01T00:00:00Z'));
  });
  it('measures runs in seconds, minutes or hours and until now when unfinished', () => {
    expect(elapsed(null, null, now)).toBe('Not started');
    expect(elapsed('2026-11-13T11:59:59.4Z', '2026-11-13T12:00:00Z')).toBe('0.6 s');
    expect(elapsed('2026-11-13T11:57:55Z', '2026-11-13T12:00:00Z')).toBe('2 min 5 s');
    expect(elapsed('2026-11-13T09:50:00Z', null, now)).toBe('2 h 10 min');
  });
  it('shows the time steps ran, counting on only while one runs', () => {
    expect(workedTime({}, now)).toBe('—');
    expect(workedTime({ worked_ms: 0, working_since: null }, now)).toBe('—');
    expect(workedTime({ worked_ms: 780_000, working_since: null }, now)).toBe('13 min 0 s');
    expect(workedTime({ worked_ms: 780_000, working_since: null }, now + 3_600_000)).toBe('13 min 0 s');
    expect(workedTime({ worked_ms: 780_000, working_since: '2026-11-13T11:58:00Z' }, now)).toBe('15 min 0 s');
  });
});

describe('bytes', () => {
  it('uses binary units', () => {
    expect(bytes(512)).toBe('512 B');
    expect(bytes(1536)).toBe('1.5 KiB');
    expect(bytes(3 * 1024 ** 3)).toBe('3.0 GiB');
    expect(bytes(null)).toBe('Not available');
  });
});
