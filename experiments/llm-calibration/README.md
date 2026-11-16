# LLM coherence calibration (v0.2.0 plan, step 8)

Measures the `coherence` judgement of ANALYZE_TOPICS (OpenAI Decisions API, `gpt-6-luna`) and the
flag threshold `LLM_INCOHERENT_FLAG_MIN`, on the lab database only. Run on 2026-11-16.

```bash
experiments/llm-calibration/run.sh synthetic --run 01a1df68-c651-76d9-ac2a-1553d486290a
experiments/llm-calibration/run.sh real --run 01a1df68-c651-76d9-ac2a-1553d486290a --run 01a1e2c4-fcee-74f6-98e5-83279470fead
experiments/llm-calibration/run.sh report      # writes output/report.txt (output/ is local, gitignored)
```

## Inputs

- Synthetic: the 7 clusters of lab run `t7-mcs100` (seed 42, document v3, `min_cluster_size` 100) where a
  target topic covers at least 75 % of the labeled members: organ donation, Olympia, gold, BIGBANG,
  stocks, France unrest, California Fitness. In each, k of the 13 shown posts (k = 0, 1, 2, 4, 6, 9,
  13) are replaced by posts of other clusters (one cluster per post where possible), and the same share of its keywords by theirs,
  so the off-subject share is known. Two replicates per level, 91 cases.
- Real: all 43 clusters of `t7-mcs100` and all 127 clusters of `junk-mcs40` (query gate off,
  `min_cluster_size` 40, built to contain junk clusters), compared with their labeled members.
- Both prompts on identical evidence: v2 (in production) and a candidate v3 that defines coherence by
  the off-subject share ("at most one post in ten off the main subject" / "main subject covers at least
  half" / "no subject covers half").
- 522 Decisions calls (182 synthetic, 340 real), 914k input tokens in total.

## Results

Synthetic (full table in `output/report.txt`):

| Off-subject share | v2 COH / MIX / INC | v2 mean P(INC) | v3 COH / MIX / INC | v3 mean P(INC) |
| --- | --- | --- | --- | --- |
| 0 | 4 / 3 / 0 | 0.000 | 4 / 3 / 0 | 0.023 |
| 0.08 | 5 / 9 / 0 | 0.001 | 9 / 5 / 0 | 0.024 |
| 0.15 | 2 / 12 / 0 | 0.002 | 1 / 13 / 0 | 0.019 |
| 0.31 | 0 / 14 / 0 | 0.006 | 1 / 13 / 0 | 0.040 |
| 0.46 | 0 / 14 / 0 | 0.040 | 0 / 14 / 0 | 0.105 |
| 0.69 | 0 / 9 / 5 | 0.436 | 0 / 10 / 4 | 0.322 |
| 1.00 | 0 / 0 / 14 | 0.991 | 0 / 0 / 14 | 0.731 |

Flag `P(INCOHERENT) >= t` against junk = off-subject share above 0.5 (28 cases):

| t | v2 precision | v2 recall | v3 precision | v3 recall |
| --- | --- | --- | --- | --- |
| 0.2 | 0.957 | 0.786 | 0.862 | 0.893 |
| 0.3 | 1.000 | 0.750 | 0.955 | 0.750 |
| 0.5 (current) | 1.000 | 0.679 | 1.000 | 0.607 |

No clean case (off-subject share at most 0.1) is flagged at any threshold from 0.1 up, with either prompt.

Real clusters:

- `MIXED` dominates with both prompts: v2 32 of 43 and 86 of 127, v3 30 of 43 and 89 of 127. The v3
  wording did not reduce it, so the overuse seen on the deploy topics (18 of 31) is not a wording issue.
  Part of it is real: the base clusters themselves show 3 of 7 `MIXED` before any contamination.
- Of 18 clusters whose labeled members are mostly `out_of_scope`, only 4 are judged `INCOHERENT` by v2
  (3 by v3). Most junk clusters are coherent junk: flower-shop ads, job ads, apartment listings,
  wedding chit-chat. They share a subject, so coherence cannot catch them; `scope` marks only 2 of the
  18 as COMMERCIAL or CHITCHAT.
- Labels are sparse per cluster (median 2 labeled members in `junk-mcs40`), so this part is qualitative.

## Decisions

- Prompt v3 is not adopted. It recognizes slightly more nearly clean clusters (0.08 share: 9 vs 5
  `COHERENT`) but compresses P(INCOHERENT) (0.73 instead of 0.99 for pure junk), lowers flag recall at
  every threshold from 0.3 up, and changes nothing on real clusters. Production stays on
  `topic-analysis-v2`; v3 is frozen in `calibrate.py` for reruns.
- The `breadth` (SPECIFIC/BROAD) question of the plan was not added: `scope` already separates EVENT
  from GENERAL, and the problem found is coherent junk, which breadth would not catch either.
- Threshold: lowering `LLM_INCOHERENT_FLAG_MIN` from 0.5 to 0.3 raises synthetic recall from 0.68 to
  0.75 at precision 1.0 with no clean cluster flagged; on real clusters it adds one chit-chat cluster.
- Open finding for a later version: catching coherent junk needs a junk/scope judgement of its own,
  not a coherence threshold.
