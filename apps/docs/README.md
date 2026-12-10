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
| `src/sidebar.mjs` | The table of contents: five sections, every page with its Vietnamese and English label (Vietnamese labels follow the admin console's Vietnamese menu names) |
| `src/content/docs/vi/` | Vietnamese pages, one file per sidebar slug, plus `index.mdx` |
| `src/content/docs/en/` | English translations, one per Vietnamese page |
| `src/styles/theme.css` | Colors and fonts aligned with `packages/ui/tokens.css` |
| `scripts/check-pages.mjs` | Sidebar and page consistency check |

## Adding a page

1. Add the slug with both labels to `src/sidebar.mjs`.
2. Create `src/content/docs/vi/<slug>.mdx` with `title` and `description` front matter.
3. Create the English translation at `src/content/docs/en/<slug>.mdx`; the check fails while either language is missing.
4. Run `npm run check:pages`.
