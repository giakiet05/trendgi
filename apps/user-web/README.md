# Public web: Trend Gì

Server-rendered public site ([ADR-0046](../../docs/adr/0046-public-site-trendgi-and-trend-publication.md)).
Every page is rendered by Astro's Node adapter from the server's publication API
(`/api/public/v1`, package `apps/server/internal/publication`). It is separate from the admin web.
The public API serves publication reads and bounded feedback/traffic submissions; Backend handlers
define the exact current interface. See the [documentation index](../../docs/README.md).

## Pages

| Path | Content |
| --- | --- |
| `/` | "Hot nhất" ranking, `?nen-tang=<source>` filter, today's posts per source |
| `/chu-de/<slug>-<shortId>` | Topic page; a wrong slug or an absorbed topic answers 301, anything not public 404 |
| `/luu-tru` | Archive, `?thang=yyyy-mm&trang=n` |
| `/ngay/dd-mm-yyyy` | Topics active on one day |
| `/linh-vuc/<slug>` | Domain ranking; 404 until `DOMAINS_ENABLED=true` (plan v0.9.1 section 3.13) |
| `/gioi-thieu`, `/phuong-phap`, `/quyen-rieng-tu` | Static pages |
| `/sitemap.xml`, `/robots.txt` | Built from the API |

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `API_URL` | `http://server:8080/api/public/v1` | Public API on the internal Docker network |
| `SITE_URL` | `https://trendgi.io.vn` | Origin used in canonical links, the sitemap and JSON-LD |
| `DOMAINS_ENABLED` | unset (`true` in `deploy/compose.dev.yaml`) | `true` shows domain chips and pages; topics carry a domain from `topic-analysis-v9` (ADR-0047) |
| `CONTACT_EMAIL` | unset | Shows the removal-request section on the privacy page |
| `HOST`, `PORT` | `0.0.0.0`, `4321` in the image | Listen address |

## Develop and verify

```sh
npm ci
API_URL=http://localhost:8090/api/public/v1 npm run dev
npm test            # unit tests of src/lib with the Node test runner
npm run build       # also the `make lint` check
```

In Docker (build context is the repository root, because the site imports `packages/ui`):

```sh
docker build -f apps/user-web/Dockerfile --target test -t thesis-web-test .
docker run --rm --network none thesis-web-test
```

Locally the stack runs it with the `web` profile: `COMPOSE_PROFILES=admin-web,user-web docker compose up -d --build user-web`
from `deploy/`, then open http://localhost:4321. The base `compose.yaml` defines the public service; the local overlay supplies development wiring.
