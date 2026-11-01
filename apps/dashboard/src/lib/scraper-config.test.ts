import { describe, expect, it } from 'vitest';
import { createDemoState } from '../data/fixtures';
import { configFingerprint } from './scraper-config';

describe('configuration changes',()=>{
  it('ignores metadata, override key order, and null versus an empty override object',()=>{
    const config=createDemoState().configs[0];
    expect(configFingerprint(config)).toBe(configFingerprint({...config,revision:99,updated_at:'later',runtime_overrides:{}}));
    expect(configFingerprint({...config,runtime_overrides:{seed_item_limit:10,target_delay_seconds:0}})).toBe(configFingerprint({...config,runtime_overrides:{target_delay_seconds:0,seed_item_limit:10}}));
  });
  it('distinguishes inheritance from an explicit override, even at the default value',()=>{
    const config=createDemoState().configs[0];
    expect(configFingerprint(config)).not.toBe(configFingerprint({...config,runtime_overrides:{seed_item_limit:100}}));
    expect(configFingerprint(config)).not.toBe(configFingerprint({...config,schedule:{...config.schedule,interval_minutes:45}}));
  });
});
