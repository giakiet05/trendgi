import { describe, expect, it } from 'vitest';
import { date, inPeriod, number, pageNumber, percent, safeLink } from './format';
import { normalizeKeyword, parseOverrides, validateSchedule, validateSeed } from './validation';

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
  it('requires valid schedule fields',()=>{const schedule={is_enabled:false,timezone:'Asia/Ho_Chi_Minh',anchor_time:'06:00',interval_minutes:30};expect(()=>validateSchedule(schedule)).not.toThrow();for(const delta of [{timezone:'Local'},{timezone:'not/a-zone'},{anchor_time:'25:00'},{interval_minutes:0}])expect(()=>validateSchedule({...schedule,...delta})).toThrow();});
  it('normalizes handles and requires platform-specific configuration',()=>{
    expect(validateSeed('threads',{target_key:' @EXAMPLE ',display_name:' Example ',is_active:true,channel_config:null}).target_key).toBe('example');
    expect(()=>validateSeed('youtube',{target_key:'example',display_name:'Example',is_active:true,channel_config:null})).toThrow();
    expect(()=>validateSeed('news',{target_key:'example',display_name:'Example',is_active:true,channel_config:null})).toThrow();
    expect(()=>validateSeed('news',{target_key:'example',display_name:'Example',is_active:true,channel_config:{publisher_id:'example.com',feed_urls:['http://example.com/rss']}})).toThrow();
    expect(()=>validateSeed('news',{target_key:'example',display_name:'Example',is_active:true,channel_config:{publisher_id:'example.com',feed_urls:['https://example.com/rss'],default_timezone:'Asia/Ho_Chi_Minh'}})).not.toThrow();
  });
  it('normalizes Unicode keywords without altering content items',()=>{expect(normalizeKeyword('  ĐẾN\tVIỆT\nNAM ')).toBe('đến việt nam');expect(()=>normalizeKeyword(' ')).toThrow();expect(()=>normalizeKeyword('ế'.repeat(201))).toThrow();});
});
