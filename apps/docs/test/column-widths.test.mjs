// Tests for src/lib/column-widths.ts: clamping, parsing and guarded storage access.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { STORAGE_KEY, clampWidth, loadWidths, parseWidths, saveWidths } from '../src/lib/column-widths.ts';

/** In-memory Storage stand-in. */
function memoryStorage() {
  const data = new Map();
  return {
    data,
    getItem: (key) => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => data.set(key, String(value)),
    removeItem: (key) => data.delete(key),
  };
}

test('clampWidth keeps values inside the limits and rounds them', () => {
  assert.equal(clampWidth(100, 200, 400), 200);
  assert.equal(clampWidth(999, 200, 400), 400);
  assert.equal(clampWidth(250.6, 200, 400), 251);
  assert.equal(clampWidth(Number.NaN, 200, 400), 200);
});

test('parseWidths keeps only finite numbers for known columns', () => {
  assert.deepEqual(parseWidths('{"sidebar":300,"toc":"wide","other":5}'), { sidebar: 300 });
  assert.deepEqual(parseWidths('not json'), {});
  assert.deepEqual(parseWidths('null'), {});
  assert.deepEqual(parseWidths(null), {});
});

test('saveWidths and loadWidths round-trip, empty widths clear the key', () => {
  const storage = memoryStorage();
  assert.equal(saveWidths({ sidebar: 280, toc: 200 }, storage), true);
  assert.deepEqual(loadWidths(storage), { sidebar: 280, toc: 200 });
  saveWidths({}, storage);
  assert.equal(storage.data.has(STORAGE_KEY), false);
});

test('storage failures fall back to defaults instead of throwing', () => {
  const broken = {
    getItem: () => { throw new Error('blocked'); },
    setItem: () => { throw new Error('blocked'); },
    removeItem: () => { throw new Error('blocked'); },
  };
  const warn = console.warn;
  console.warn = () => {};
  try {
    assert.deepEqual(loadWidths(broken), {});
    assert.equal(saveWidths({ toc: 200 }, broken), false);
    assert.equal(saveWidths({ toc: 200 }, undefined), false);
  } finally {
    console.warn = warn;
  }
});
