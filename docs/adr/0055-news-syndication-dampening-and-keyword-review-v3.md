# ADR-0055: News Syndication Dampening (Social Resonance Gate) and Keyword Review v3

- Status: Accepted, amended by [ADR-0056](0056-topic-centred-pipeline.md) (2026-12-24)
- Date: 2026-12-12
- Related: ADR-0045 (Source Share Cap), ADR-0052 (Cross-Platform Gate), ADR-0039 (Decisions API), `docs/v0.9.15-plan.md`

## Context

Seven days of production observation on `homeserver` (05/12–12/12/2026) revealed two coupled causes behind current-affairs (`NEWS`) dominance (15/40 trends, 37.5%; 0 `DRAMA`, 0 `TECH`):

1. **News syndication bias:** Twenty-six RSS news publishers republish identical press/wire stories with uniform titles. Even with `PROCESSING_SOURCE_MAX_SHARE=0.5`, news sat at 35.2% of `run_documents` (below the cap), and 10–15 outlets easily cleared `min_items=10` and `single_source_min_channels=6` despite near-zero social discussion.
2. **Overly strict keyword review (`keyword-review-v2`):** 59/70 proposals (84.3%) in 72h scored `< 60` (`auto_approve_min_score=60`), leaving only 4 active keywords per scraper. Entertainment proposals passing all four rubric flags (`specific`, `novel`, `searchable`, `safe`) were still rejected because `decision` penalized topics marked `"chưa thành trend"` or `STABLE`, or penalized prior keywords that expired by routine 24h TTL.

## Decision

1. **Lower per-source corpus cap:** Reduce `PROCESSING_SOURCE_MAX_SHARE` from `0.50` to `0.35` and tighten the single-source soft gate (`single_source_dominance=0.80`, `single_source_z_bonus=3.5`).
2. **Add a soft News Social Resonance Gate in `detection.py`:** Introduce three optional `DetectionParameters` fields with neutral defaults (`news_dominant_share=0.70`, `news_dominant_min_social_items=0`, `news_dominant_z_bonus=0.0` for backward-compatible replays; production defaults `0.70`, `3`, `3.0`). When `news` accounts for at least `news_dominant_share` of the detection window and non-news social posts are below `news_dominant_min_social_items`, add `news_dominant_z_bonus` to the required z-score threshold (reason `BELOW_NEWS_SOCIAL_THRESHOLD`).
3. **Upgrade keyword review prompt to `keyword-review-v3`:** Clarify in `REVIEW_QUESTIONS` (`decision`) not to reject proposals solely because a topic is not yet a trend, is `STABLE`, or had prior keywords stop due to routine TTL expiration; tighten only when earlier keywords stopped due to `EMPTY_CRAWLS` or low yield.

## Consequences

- Syndicated press-release spikes without social engagement no longer crowd out multi-platform social trends, while major breaking news still opens when z-score exceeds the raised soft threshold or gathers at least 3 social posts.
- Historical runs replay identically because the new detection fields default to `0` / `0.0`.
- Valid non-news keyword proposals (Entertainment, Sports, Tech, Lifestyle) pass Decisions API review more consistently.
