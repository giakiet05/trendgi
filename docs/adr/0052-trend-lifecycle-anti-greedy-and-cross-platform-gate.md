# ADR-0052: Anti-Greedy Trend Lifecycle, Wave Hysteresis, and Cross-Platform Soft Gate

- **Status:** Superseded by [ADR-0056](0056-topic-centred-pipeline.md) (2026-12-24)
- **Date:** 2026-12-09
- **Related:** [ADR-0019](0019-trend-lifecycle-v2.md), [ADR-0045](0045-source-share-cap-in-select-documents.md), [v0.9.14-plan.md](../v0.9.14-plan.md)

## Context

Live production observations on `v0.9.13` revealed three recurring failure modes in causal online trend detection and lifecycle management:

1. **Greedy status flapping and premature ending:** Evaluating raw 24h share every 6 hours caused trends to flip rapidly across `RISING`/`STABLE`/`FALLING` on diurnal posting dips and close to `ENDED` after only 2 runs (12h) below `end_level`, even when readers still expect a cooling-down window.
2. **False wave inflation (wave spam):** Using `dip_ratio=0.67` and `rise_ratio=1.5` without cooldown or peak-magnitude guards allowed minor diurnal rebounds to increment `wave` (e.g., 3 waves within 36 hours on `Egroup` with decreasing peaks).
3. **Single-platform dominance:** `detection.py` enforced `min_channels` without distinguishing whether all channels came from a single platform, and broken RSS feeds injected future `published_at` timestamps (`> collected_at`).

## Decision

1. **Anti-greedy lifecycle guards (`processing/lifecycle.py`, `LifecycleParameters`):**
   - `share_ema_alpha` (`0.6` in deploy; neutral `1.0` default for historical replays) smooths raw 24h share before state transitions.
   - `min_active_dwell_hours` (`12` in deploy; `0` default) holds `RISING`/`STABLE` before allowing `FALLING` (`DWELL_HOLDING`).
   - `min_falling_hours` (`24` in deploy; `0` default) combined with `end_confirm_runs=4` enforces a cooling-down grace period (`GRACE_PERIOD_HOLDING`) before `ENDED`.
   - `wave_cooldown_hours` (`24` in deploy) and `wave_min_peak_fraction` (`0.35` in deploy) require sufficient cooling time and rebound magnitude before opening `wave + 1`.
2. **Soft cross-platform gate (`processing/detection.py`, `DetectionParameters`):**
   - Record `sources_count` and `dominant_source_share` on every `Detection`.
   - When `sources_count <= 1` or `dominant_source_share >= single_source_dominance` (`0.90`), require stricter channel spread (`single_source_min_channels=6`) and z-score margin (`single_source_z_bonus=2.0`) instead of hard-blocking single-source news/breaking events.
3. **Future timestamp clamping (`preprocessing/selection.py`):**
   - Clamp `published_at > collected_at + 15m` to `collected_at` with a structured warning log.

## Consequences

- Historical run snapshots and existing unit tests replay identically because schema defaults remain neutral; new production runs pick up the v0.9.14 tuned defaults via `deploy/compose.yaml` and the dashboard config API.
- Single-platform spam trends face a higher bar while legitimate breaking news with wide channel spread still opens.
