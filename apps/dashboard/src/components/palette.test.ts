import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { asSourceKey, sourceKeys, sourcePalette } from '@thesis/ui/palette';
import { sources } from '../data/contracts';
import { palette } from './charts';

/**
 * Read packages/ui/tokens.css, the CSS half of the shared palette. Vitest stubs CSS imports,
 * so the file is read from disk; tests run from apps/dashboard locally and in the Docker image.
 */
function tokens(): string {
  return readFileSync(resolve(process.cwd(), '../../packages/ui/tokens.css'), 'utf8');
}

describe('shared source palette (packages/ui)', () => {
  it('covers exactly the dashboard sources', () => {
    expect([...sourceKeys].sort()).toEqual([...sources].sort());
    expect(palette).toBe(sourcePalette);
  });

  it('matches the --source-* custom properties in tokens.css', () => {
    const css = tokens();
    for (const key of sourceKeys) expect(css).toContain(`--source-${key}:${sourcePalette[key]};`);
  });

  it('narrows only known source keys', () => {
    expect(asSourceKey('tiktok')).toBe('tiktok');
    expect(asSourceKey('instagram')).toBeNull();
    expect(asSourceKey(null)).toBeNull();
  });
});
