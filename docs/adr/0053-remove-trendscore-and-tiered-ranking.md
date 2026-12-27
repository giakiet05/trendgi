# ADR-0053: Remove TrendScore and Adopt Transparent Tiered Ranking

- **Status:** Accepted, amended by [ADR-0056](0056-topic-centred-pipeline.md) (2026-12-24); ranking superseded by [ADR-0058](0058-three-part-trend-ranking.md) (2026-12-27)
- **Date:** 2026-12-09
- **Related:** [ADR-0046](0046-public-site-trendgi-and-trend-publication.md), [ADR-0052](0052-trend-lifecycle-anti-greedy-and-cross-platform-gate.md), [v0.9.14-plan.md](../v0.9.14-plan.md)

## Context

`TrendScore` combined five signals (`burst`, `velocity`, `spread`, `coverage`, `engagement`) using ten hand-tuned heuristic parameters (`n_star`, `k_b`, `k_v`, `rho`, `k_e`, `w_b`, `w_v`, `w_s`, `w_c`, `w_e`) with no ground-truth calibration:

- `STABLE` trends at their peak had `velocity = 0`, causing them to rank below smaller newly-opened trends.
- News-only trends lacked social engagement metrics (`engagement = None`), triggering weight re-normalization that distorted cross-topic comparisons.
- End users could not interpret an opaque `/100` score on Trend Gi, whereas raw metrics (`items`, `platforms`, `interactions`) are immediately transparent and defensible.

## Decision

1. **Replace TrendScore-based ranking with transparent tiered ranking (`publication/service.go`):**
   - Tier 1: Lifecycle status (`RISING` / `STABLE` > `FALLING` > `CANDIDATE` > `ENDED`).
   - Tier 2: Cross-platform breadth (`>= 2` active platforms > single platform).
   - Tier 3: Volume (`items` descending), tie-broken by `interactions_total` descending, `last_seen_at` descending, and `topic_id` ascending.
2. **Remove TrendScore UI from User Web and Admin Web:**
   - Replace TrendScore KPI/leaderboard columns with active platform count (`N/5`) and raw volume/interactions; remove `ScoreBreakdownPanel` from Admin trend detail and `ZChart` from User Web.
3. **Preserve backward compatibility:**
   - Existing MongoDB `processing_config`, `pipeline_runs`, and `trends` documents carrying legacy `score` fields continue to deserialize without migration or runtime errors.

## Consequences

- Ranking behavior is deterministic, explainable in one sentence, and free of uncalibrated heuristic weights.
- Legacy documents remain readable with zero downtime on production rollout.
