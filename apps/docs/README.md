# TrendGi documentation site

Static documentation site built with Astro Starlight ([ADR-0054](../../docs/adr/0054-documentation-site-starlight.md)).
Vietnamese is the default locale (`/vi/`), English is the second locale (`/en/`). The bare domain redirects to `/vi/`.

## Commands

| Command | What it does |
| --- | --- |
| `npm ci` | Install the pinned dependencies |
| `npm run dev` | Start the dev server at http://localhost:4322 |
| `npm run build` | Build the static site into `dist/` (includes the Pagefind search index) |
| `npm run preview` | Serve the built `dist/` locally |
| `npm run check:pages` | Check that the sidebar and the page files agree |
| `npm test` | Run the unit tests of the helper scripts |

## Layout

| Path | Responsibility |
| --- | --- |
| `astro.config.mjs` | Starlight settings: locales, theme, search, sidebar |
| `src/sidebar.mjs` | The table of contents: six sections, every page with its Vietnamese and English label (Vietnamese labels follow the admin console's Vietnamese menu names) |
| `src/content/docs/vi/` | Vietnamese pages, one file per sidebar slug, plus `index.mdx` |
| `src/content/docs/en/` | English translations, one per Vietnamese page |
| `src/styles/theme.css` | Colors and fonts aligned with `packages/ui/tokens.css` |
| `scripts/check-pages.mjs` | Sidebar and page consistency check |
| `src/components/Figure.astro` | Embeds one interactive figure: `<Figure name="simulator" />` |
| `src/explainer/vi/*.html`, `explainer.js`, `explainer.css` | Interactive figures of the pipeline and trend pages (source, Vietnamese) |
| `src/explainer/en/*.html`, `explainer.en.js` | English figures, generated; do not edit by hand |
| `src/explainer/i18n/en.json` | English text of the figures, keyed by a hash of each Vietnamese segment |
| `scripts/explainer_i18n.py` | Regenerates the English figures from the Vietnamese ones |

## Adding a page

1. Add the slug with both labels to `src/sidebar.mjs`.
2. Create `src/content/docs/vi/<slug>.mdx` with `title` and `description` front matter.
3. Create the English translation at `src/content/docs/en/<slug>.mdx`; the check fails while either language is missing.
4. Run `npm run check:pages`.

## Changing an interactive figure

1. Edit the Vietnamese fragment in `src/explainer/vi/` or the runtime `src/explainer/explainer.js`.
2. Run `python3 scripts/explainer_i18n.py dump src/explainer`, then add an English entry to `src/explainer/i18n/en.json` for every new key in `segments.vi.json`.
3. Run `python3 scripts/explainer_i18n.py apply src/explainer`; it exits 1 while any key is missing.
