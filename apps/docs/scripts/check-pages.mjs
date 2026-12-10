/**
 * Check that the sidebar and the page files agree (ADR-0054).
 *
 * Rules:
 * - every sidebar slug has a Vietnamese page (Vietnamese is the default locale and the translation fallback);
 * - every Vietnamese page except the home page is listed in the sidebar;
 * - every English page has a Vietnamese counterpart;
 * - every Vietnamese page has an English translation, so neither language falls back to the other.
 *
 * Run with `npm run check:pages`; exits with status 1 and lists the problems when a rule fails.
 */
import { readdirSync, statSync } from 'node:fs';
import { join, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { SECTIONS } from '../src/sidebar.mjs';

/**
 * List page slugs of one locale directory.
 *
 * @param {string} dir Locale directory such as `src/content/docs/vi`.
 * @returns {Set<string>} Slugs like `start/intro`; `index` for the home page. Empty when the directory is missing.
 */
export function listSlugs(dir) {
  const slugs = new Set();
  /** @param {string} current */
  const walk = (current) => {
    let entries;
    try {
      entries = readdirSync(current);
    } catch (error) {
      if (error.code === 'ENOENT') return;
      throw new Error(`failed to read ${current}: ${error.message}`, { cause: error });
    }
    for (const name of entries) {
      const path = join(current, name);
      if (statSync(path).isDirectory()) walk(path);
      else if (/\.mdx?$/.test(name)) slugs.add(relative(dir, path).split(sep).join('/').replace(/\.mdx?$/, ''));
    }
  };
  walk(dir);
  return slugs;
}

/**
 * Compare sidebar slugs with the page files.
 *
 * @param {string[]} sidebarSlugs Slugs listed in the sidebar.
 * @param {Set<string>} viSlugs Vietnamese page slugs.
 * @param {Set<string>} enSlugs English page slugs.
 * @returns {string[]} Human-readable problems; empty when everything agrees.
 */
export function findProblems(sidebarSlugs, viSlugs, enSlugs) {
  const problems = [];
  const listed = new Set(sidebarSlugs);
  for (const slug of sidebarSlugs) if (!viSlugs.has(slug)) problems.push(`sidebar slug has no Vietnamese page: ${slug}`);
  for (const slug of viSlugs) if (slug !== 'index' && !listed.has(slug)) problems.push(`Vietnamese page missing from sidebar: ${slug}`);
  for (const slug of enSlugs) if (!viSlugs.has(slug)) problems.push(`English page has no Vietnamese counterpart: ${slug}`);
  for (const slug of viSlugs) if (!enSlugs.has(slug)) problems.push(`Vietnamese page has no English translation: ${slug}`);
  const seen = new Set();
  for (const slug of sidebarSlugs) {
    if (seen.has(slug)) problems.push(`sidebar slug listed twice: ${slug}`);
    seen.add(slug);
  }
  return problems;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const docs = fileURLToPath(new URL('../src/content/docs/', import.meta.url));
  const sidebarSlugs = SECTIONS.flatMap((section) => section.pages.map((page) => page.slug));
  const vi = listSlugs(join(docs, 'vi'));
  const en = listSlugs(join(docs, 'en'));
  const problems = findProblems(sidebarSlugs, vi, en);
  if (problems.length) {
    console.error(JSON.stringify({ level: 'error', msg: 'docs pages and sidebar disagree', problems }, null, 2));
    process.exit(1);
  }
  console.log(JSON.stringify({ level: 'info', msg: 'docs pages match the sidebar', sidebar: sidebarSlugs.length, vi: vi.size, en: en.size }));
}
