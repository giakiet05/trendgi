# Collection sources

Reviewed against the v0.9.13 source on 2026-12-08. This document consolidates RSS, record-format, source-feasibility and seed-selection notes. It describes supported code paths; it does not certify today's availability of any external endpoint or reproduce a deployment's target list.

## Supported sources

| Source | Seed collection | Keyword collection | Main implementation |
| --- | --- | --- | --- |
| News | Configured RSS publishers and feeds | Unsupported | [News collector](../apps/scraper/news/src/news_scraper/collector.py) |
| Threads | Configured profiles in a persistent authenticated browser | Browser search | [Threads scraper](../apps/scraper/threads/src/threads_scraper) |
| TikTok | Configured creators in a persistent browser | Browser search | [TikTok scraper](../apps/scraper/tiktok/src/tiktok_scraper) |
| YouTube | Channel uploads through the Data API | Data API search | [YouTube scraper](../apps/scraper/youtube/src/youtube_scraper) |
| Facebook | Public Pages and public Groups | Signed-in search or DuckDuckGo permalink discovery, depending on mode | [Facebook scraper](../apps/scraper/facebook/src/facebook_scraper) |

All sources emit the [shared raw-event contract](trend-data.md) and follow the [common run-control and publication rules](scraping.md). Collection settings and optional enrichment are source-specific; runtime defaults come from the source service, not this table.

## News: RSS, publishers and records

RSS is a publisher's current list of articles, not an exhaustive historical API. Repeating polls can create another observation of the same article, but cannot recover an article that has already disappeared from all monitored feeds. A successfully fetched empty feed is different from a failed or unparseable feed.

A publisher can provide an RSS index page or explicit feed URLs. Each API seed carries a complete publisher definition, including identity and an optional source timezone. News rejects keyword targets. CLI reference publishers are in [seeds.json](../apps/scraper/news/seeds.json); Backend-managed targets are independent.

### Record identity and time

- `source` is `news`; publisher identity belongs to the author/channel metadata. Different publishers are not different platform values.
- `external_id` is the canonical article URL. A fresh `event_id` identifies each observation; a repeated article in another poll remains the same content item.
- `published_at` is parsed from the RSS timestamp or supported article metadata. A missing timezone is accepted only when an explicit publisher timezone is configured. Tuoi Tre's reference seed specifies `Asia/Ho_Chi_Minh`; this is not a global fallback.
- Normalized title/text decode HTML entities. RSS provenance retains raw publication values and feed observations for audit.
- Engagement not present in RSS remains unavailable. Do not manufacture views, reactions or shares as zero.

See [the parser](../apps/scraper/news/src/news_scraper/parser.py) for the exact URL, timestamp and provenance rules and [the shared validator](../packages/contracts/src/trend_contracts) for required fields. Example article content in old notes is illustrative data, not a contract fixture.

### Feed publication and deduplication

The collector keeps only the active feed wave, bounded by worker count. Each completed feed is parsed and published immediately. A run-wide set of canonical URLs suppresses duplicates between feeds and publishers. The first completed discovery wins; later feeds do not amend an event already sent to Kafka. A new poll starts a new dedup set.

Pause/cancel waits for in-flight feed requests and publication to reach a safe boundary. A partial Kafka failure retains acknowledged counts and ends with a publication error; it does not blindly resend the feed.

### Selecting and maintaining publishers

Use the checked-in publisher definitions as reference data, then verify a proposed publisher with a bounded poll before enabling a schedule. Confirm publisher identity, feed scope, freshness, timezone handling, redirects and duplicate article URLs. A historical RSS survey is not a current health check.

The former survey's staged expansion list is superseded by the publisher definitions already present in the collector. Missing publishers should be assessed individually; guessing an `/rss` path or assuming a response is an active feed is insufficient.

## Threads

The implemented collector uses a persistent browser and its signed-in session. Profile extraction and keyword search are browser paths; official Threads API OAuth examples from the earlier feasibility notes are not the production control or collection mechanism.

Keep target author validation, partial-result accounting and source timeouts distinct from successful Kafka publication. Search can return off-query posts; the Processor's relevance gate handles analytical eligibility separately from collection.

If an official API adapter is considered later, its permissions, quotas and available discovery endpoints need a fresh provider review. This cleanup does not claim that the old OAuth and rate-limit notes are current.

## TikTok

The service owns the persistent browser runtime and collects creator/search results using the source-specific response and page parsing code. Video transcripts and media archival are optional enrichment; counters distinguish discovered, parsed and acknowledged output.

Browser restrictions, session expiry, challenge pages and source throttling can interrupt a run. Diagnose them from source error codes and retained progress rather than treating every empty result as zero content. Existing challenge/session configuration is unchanged by this documentation cleanup.

The old automation notes contained dated smoke runs, search-tab comparisons and local browser observations. Those observations explain investigation history, not a guarantee of current platform behavior or a recipe for changing collection settings. See [the TikTok README](../apps/scraper/tiktok/README.md), tests and ADRs for the supported service interface.

## YouTube

The collector uses the YouTube Data API for channel uploads, search and video metadata. A publisher's uploads playlist and keyword search are distinct discovery paths. Quota, unavailable videos and transcript availability can limit a poll; a missing transcript does not invalidate the raw video observation.

Keep the Data API credentials private and use the source's runtime configuration for request and item limits. This document does not assign a fixed provider quota. See [the implementation guide](../apps/scraper/youtube/README.md).

## Facebook

Two collection modes are implemented: logged-out collection and an operator-authenticated persistent session. Public Page and Group feeds are supported; the collector does not join private Groups. Logged-out feeds may stop at a login wall; historical observations of a small number of posts are not a stable platform limit.

Keyword discovery can use DuckDuckGo's Facebook permalinks or signed-in Facebook search according to configuration. The parser maps SSR/GraphQL Story data into the common raw event. Images and comments are optional where the configured source path supports them.

Personal authors use a salted pseudonym; Page publishers and Group provenance retain the supported public metadata. The salt belongs in deployment configuration. Authentication failures and expired sessions must remain explicit failures, not empty successful collections.

The current capability supersedes the early logged-out feasibility survey. Source modes, safe session setup and test fixtures are described in [the Facebook README](../apps/scraper/facebook/README.md) and [ADR-0028](adr/0028-facebook-signed-in-session-and-images.md), [ADR-0040](adr/0040-facebook-public-group-seeds.md).

## Seed selection and independent spread

The old candidate list recorded a dated experimental selection and import, not the current MongoDB state. Retained local candidate material is under the ignored planning folder. Do not seed a deployment automatically from a documentation table.

Select accounts individually, record their source identity, and check freshness and collection success. A brand appearing on several platforms is not automatically several independent publishers. Cross-posted copies can inflate apparent spread; collection provenance and the Processor's channel/count rules must remain inspectable.

Source balancing is an analytical selection option in `SELECT_DOCUMENTS`; it does not delete observations or silently rewrite scraper output. See [data processing rules](trend-processing.md).
