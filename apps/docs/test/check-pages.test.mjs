// Tests for scripts/check-pages.mjs: sidebar and page files must agree.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { findProblems, listSlugs } from '../scripts/check-pages.mjs';
import { SECTIONS } from '../src/sidebar.mjs';

test('findProblems returns nothing when sidebar and pages agree', () => {
  const problems = findProblems(['a/b', 'c'], new Set(['index', 'a/b', 'c']), new Set(['index', 'a/b', 'c']));
  assert.deepEqual(problems, []);
});

test('findProblems reports a sidebar slug without a Vietnamese page', () => {
  assert.deepEqual(findProblems(['a', 'b'], new Set(['a']), new Set(['a'])), ['sidebar slug has no Vietnamese page: b']);
});

test('findProblems reports an unlisted Vietnamese page but not the home page', () => {
  assert.deepEqual(findProblems(['a'], new Set(['index', 'a', 'stray']), new Set(['index', 'a', 'stray'])), ['Vietnamese page missing from sidebar: stray']);
});

test('findProblems reports an English page without a Vietnamese counterpart', () => {
  assert.deepEqual(findProblems(['a'], new Set(['a']), new Set(['a', 'only-en'])), ['English page has no Vietnamese counterpart: only-en']);
});

test('findProblems reports a Vietnamese page without an English translation', () => {
  assert.deepEqual(findProblems(['a', 'b'], new Set(['a', 'b']), new Set(['a'])), ['Vietnamese page has no English translation: b']);
});

test('findProblems reports duplicate sidebar slugs', () => {
  assert.deepEqual(findProblems(['a', 'a'], new Set(['a']), new Set(['a'])), ['sidebar slug listed twice: a']);
});

test('listSlugs walks nested folders, keeps md and mdx, ignores other files', () => {
  const dir = mkdtempSync(join(tmpdir(), 'docs-slugs-'));
  try {
    mkdirSync(join(dir, 'start'));
    writeFileSync(join(dir, 'index.mdx'), '');
    writeFileSync(join(dir, 'start', 'intro.md'), '');
    writeFileSync(join(dir, 'start', 'image.png'), '');
    assert.deepEqual([...listSlugs(dir)].sort(), ['index', 'start/intro']);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('listSlugs returns an empty set for a missing directory', () => {
  assert.equal(listSlugs(join(tmpdir(), 'does-not-exist-docs-slugs')).size, 0);
});

test('the real sidebar matches the real pages', () => {
  const docs = new URL('../src/content/docs/', import.meta.url).pathname;
  const slugs = SECTIONS.flatMap((section) => section.pages.map((page) => page.slug));
  assert.deepEqual(findProblems(slugs, listSlugs(join(docs, 'vi')), listSlugs(join(docs, 'en'))), []);
});
