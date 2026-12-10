# ADR-0054: Documentation Site with Astro Starlight

- **Status:** Accepted
- **Date:** 2026-12-10
- **Related:** [ADR-0046](0046-public-site-trendgi-and-trend-publication.md)

## Context

TrendGi has many design documents (`docs/*.md`, 53 ADRs, version plans), but no single place where a new reader can learn how to use and run the system. The numbered documents (`docs/00`–`05`) were written before implementation and are out of date. A separate interactive explainer page covers the pipeline and the trend lifecycle in plain language, but it lives outside the repository and is not versioned with the code.

The documentation must:

- serve every reader: dashboard users, public-site readers and administrators;
- combine explanations ("how it works") with task guides and reference tables, like the documentation of a library or framework;
- be available in Vietnamese and English;
- keep the interactive figures of the explainer (sliders, step-by-step clustering, lifecycle simulator);
- stay correct as the code changes;
- remain readable when the homeserver is down, because that is when operators need it most.

## Decision

1. **Framework: Astro Starlight** in a new `apps/docs` application.
   - Astro is already used by `apps/user-web` (ADR-0046), so no new ecosystem is added. Pin `astro` to the same version as `apps/user-web`.
   - Content is Markdown/MDX under `src/content/docs`. Starlight provides navigation, sidebar, dark mode, static full-text search (Pagefind) and internationalization.
   - Interactive figures are plain JavaScript and are ported into Astro components embedded in MDX.
2. **Languages:** Vietnamese is the default locale at `/vi/`, English at `/en/`. Both locales share one page tree and one slug per page. Pages are written in Vietnamese first; until a translation exists, Starlight serves the Vietnamese page with a notice.
3. **Structure:** five sections ordered for reading:
   - *Start here*
   - *User guide* (admin console insights and the public site)
   - *Admin guide*
   - *How it works* (the explainer content)
   - *Reference* (configuration parameters, status and reason codes, environment variables, API, data model, ADR index)

   Production operations (homeserver, deployment, scraping accounts) are out of scope for now.
4. **Output and hosting:** fully static build (`output: 'static'`), hosted on a static host outside the homeserver (GitHub Pages or Cloudflare Pages) under a `docs.` subdomain of the public domain. The hosting workflow is added in a later change.

### Alternatives considered

| Option | Why not chosen |
|---|---|
| Docusaurus | Heavier and React-based; its docs versioning is not needed yet. |
| VitePress | Vue-based, so the interactive figures would have to be rewritten. |
| MkDocs Material | Python toolchain with no shared code with the existing frontends. |
| Interactive artifact page only | Not versioned with the code; one long page is hard to search and to keep in sync. |
| Hosting on the homeserver (Coolify) | The documentation would be down together with the system, and every release tag recreates all containers. |

## Consequences

- Documentation changes can ship in the same pull request as the code they describe.
- Two new npm dependencies (`astro`, `@astrojs/starlight`) are scoped to `apps/docs`. They are build-time only, and the static output has no runtime server.
- Writing in two languages roughly doubles the writing effort. Vietnamese-first keeps the site usable during translation.
- Reference pages that copy values from code (configuration defaults, codes) can drift. They should be checked against the code in every change that touches those values.
