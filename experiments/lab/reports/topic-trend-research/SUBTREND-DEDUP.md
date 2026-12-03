# Duplicate-heavy subtrend consolidation

Date: 2026-12-03. Base: `origin/dev` / `959e277`. Worktree branch: `codex/subtrend-dedup`.

## Result

The production `valley_carve` path now consolidates copied same-story fragments after graph clustering and before topic matching. Clean offline replay produces **one organ-donation trend on all six corpus/seed combinations**. The other **13 labeled events retain exactly the same coverage, purity, fragmentation and expectation results** as the freshly reproduced baseline.

- Processor unit suite: **371/371 passed**, with `RuntimeWarning` treated as an error (baseline: 358 tests).
- Research candidate tests: **16/16 passed**.
- Production/research labels agree exactly on **354/354 windows**: 59 runs × 3 seeds × 2 corpora.
- Compact acceptance checks: **26/26 passed**, with the stricter pre-existing ECCO caveat recorded separately below.
- Cold, uncached 19,904-document window, 4 CPUs / 3 GiB limit: **16.596 seconds**, **668.566 MiB peak RSS**, **747.754 MiB cgroup peak**. Consolidation itself took **0.456 seconds**.
- Original checkout remains `feat/auto-approve` at `a0e21f5`; no source files there changed. No database, deployed service, homeserver, or LLM backtest was modified or invoked.

Evidence: [compact summary](results/subtrend-dedup-summary.json), [production replay](results/subtrend-dedup-production-3seeds.json), [resource benchmark](results/subtrend-resource-production.json).

## Measured cause

The handoff correctly identified copied fragments, but its proposed graph-isolation and threshold explanation needed qualification:

1. The `151` and `1a5` families can already be separate **coarse Louvain groups**, so lowering the Stage 2 `max_emb_r` does not join them.
2. At full-corpus run 52, `98` was carved from a coarse group **different from the main organ topic**. Its subcluster/remainder cosine was `0.292`, even though its cosine against the final organ topic was high. The `.88 -> .80` carve gate therefore does not fix it.
3. Nearest-neighbor saturation is real for the larger copied families, but outgoing neighbors entirely inside a family do not imply zero incoming/SNN boundary edges. With self excluded, 19 documents cannot supply 20 internal neighbors.
4. Window-specific features differ from the final MongoDB snapshot in the handoff. Flat-corpus `151` at its trend-opening run has lexical cosine `0.28295`; flat `1a5` has centered cosine `0.79922`. The proposed `.80/.35` merge misses both cases.

Exact normalized duplicate share is the discriminating evidence in this corpus:

| Group | Excess exact-copy share |
|---|---:|
| Full `151` satellite | 0.5185–0.7308 |
| Full `98` satellite | 0.5714–0.6667 |
| Full `1a5` satellite | 0.7529–0.7619 |
| Main organ topic | 0–0.05425 |
| Binance event, runs 38 / 57 | 0.0303 / 0.00680 |

Evidence: [full diagnostic](results/subtrend-diagnostics-baseline-s42.json), [flat diagnostic](results/subtrend-diagnostics-flat-baseline-s42.json).

## Alternatives and implementation

All screening rows below use seed 42 and the same graph, matching and trend simulator. They are experiments, not universal thresholds.

| Variant | Full organ trends | Flat organ trends | Outcome |
|---|---:|---:|---|
| Original production baseline | 3 | 3 | Reproduces duplicate openings |
| Semantic/lexical `.80/.30`, no duplicate gate, closest anchor | 1 | 3 | Rejected: full Binance purity falls `0.8782 -> 0.1819`; flat expectations fall `85.45% -> 83.64%` |
| `.80/.30`, duplicate share ≥ .50, closest anchor | 1 | 3 | Preserves other events but misses flat fragments |
| `.79/.25`, duplicate share ≥ .50, closest anchor | 1 | 2 | Copies choose a small nearby fragment instead of the main topic |
| **`.79/.25`, duplicate share ≥ .50, largest eligible frozen anchor** | **1** | **1** | Selected, then validated on seeds 43/44 |

The last allocation defect was measured directly at flat run 31. A 27-copy satellite could join the main 921-document cluster (`emb=.85317`, `lex=.28295`), but similarity-first ranking chose a closer 27-document fragment (`emb=.92223`, `lex=.29978`). That created a second 54-document story and another trend. Largest-eligible-anchor ranking resolves this without relaxing the semantic gates further.

The [historical matching trace](results/subtrend-anchor-failure-trace.json) reproduces that 54-document group before and after SmartMatch with no merge-guard movements at its birth. The allocation error is therefore already present before matching.

Implementation:

- New pure helper: `apps/processor/src/trend_processor/processing/story_fragments.py`.
- Two-line integration in `processing/clustering.py`, immediately after `valley_carve_cluster` and before `describe` / `MATCH_TOPICS`.
- A satellite must have at least half its original member count accounted for by excess exact copies: `(nonempty texts - distinct nonempty texts) / original cluster size >= .50`.
- Text identity uses Unicode NFC, casefold and whitespace normalization. Empty text is never duplicate evidence; numbers, accents and punctuation remain meaningful.
- Both centered embedding cosine `>= .79` and sparse lexical cosine `>= .25` must hold against the same eligible anchor.
- Original anchors are processed largest first and retain their original centroids and sizes. Similarity and label order break size ties. Merged satellites cannot become intermediate bridges.
- Every document is retained. Negative outlier labels stay negative. There are no event names, source-specific rules or ground-truth IDs in production logic.

`max_emb_r=.88`, graph construction, feature centering/IDF, topic matching and lifecycle rules remain unchanged. Near-duplicate graph collapse was not needed: it would also require defining weighted graph mass, CPM penalties, true member counts and feature fitting, which is substantially broader than this correction.

## Three-seed comparison

The baseline is re-executed production clustering with a fixed offline SmartMatch/trend simulator, without an LLM. It is not the historical full-LLM report.

| Metric, seeds 42 / 43 / 44 | Baseline | Production correction |
|---|---|---|
| Full organ trend openings | 3 / 3 / 4 | **1 / 1 / 1** |
| Flat organ trend openings | 3 / 3 / 3 | **1 / 1 / 1** |
| Full mean ARI | 0.869367 | **0.883733** |
| Flat mean ARI | 0.867033 | **0.878200** |
| Flat mean expectations | 84.2433% | 84.2433% |
| Flat labels meeting all expectations | 7.3333 / 14 | 7.3333 / 14 |
| Flat mean false-positive flags | 2.6667 | 2.6667 |
| Flat small-label purity passes | 6 / 7 | 6 / 7 |
| Flat ECCO purity | .882 / .882 / .863 | Exact preservation |
| Full ECCO purity | .6597 / .6461 / .6513 | Exact preservation |
| Full Learjet trends / orphan runs | 1 / 0 on every seed | Exact preservation |
| Seven large labels | Fragment count 1 on every seed | Exact preservation |

Organ coverage and purity improve on every seed. All metrics for the other 13 labels are exactly preserved. The official organ fragmentation metric was already `1` while duplicate trends existed; a separate trend-opening trace is therefore required for this bug.

Exhaustive original-satellite/anchor audits across all 354 windows record **296 merge observations**, all belonging to the same three organ-copy families. There are no known-event label-dilution flags, and no other satellite family was merged. These are repeated observations across windows/seeds, not 296 unique trends.

Audits: [seed 42](results/subtrend-merge-review-largest-s42.json), [seed 43](results/subtrend-merge-review-largest-s43.json), [seed 44](results/subtrend-merge-review-largest-s44.json).

## Limits and handoff discrepancies

- **Strict full-corpus ECCO floor:** if `purity >= .65` means every seed, the original baseline already fails on seed 43 (`.6461`). The correction preserves that exact value; the three-seed mean is `.65237`. This is recorded as a caveat, not rounded into a pass.
- Learjet retains its one trend, zero orphan runs and all measured statistics. The offline global Learjet purity values (`.334/.328/.337`) are also unchanged. This report does not reinterpret the handoff's historical LLM description of a “clean” trend as a new purity result.
- Fresh replay does not prove that pre-existing duplicate topic IDs in a live database disappear. Existing histories and merge guards require a separately approved migration or fresh backtest; no cleanup was attempted.
- Some `98` family documents are baseline outliers. Post-cluster consolidation joins assigned fragments and deliberately does not recover negative-label documents.
- The chosen thresholds are empirical for these exports. Exact-copy evidence does not establish authenticity, and future copied independent events can still require additional validation.
- No full LLM backtest was run. The handoff requires explicit approval before spending the estimated ~3M input tokens.
- Ruff was unavailable in the existing image and local caches. Its attempted container invocation exited 127; no package was installed. Unit tests, replay parity, acceptance assertions and whitespace checks were executed.

## Reproduce locally

Use the existing image and exported caches; these commands do not read `.env`, start the deployed stack, or use the network. Run from this worktree:

```bash
cd /home/giakiet05/programming/thesis/.worktrees/exp-topic-trend
TASK_IMAGE=ghcr.io/giakiet05/thesis-processor:v09-groups
```

Unit suite:

```bash
docker run --rm --pull=never --no-healthcheck --network none --cpus=2 --memory=2g \
  --entrypoint python3 -e PYTHONDONTWRITEBYTECODE=1 -e PYTHONPATH=/src \
  -e OPENBLAS_NUM_THREADS=1 -e NUMBA_NUM_THREADS=2 \
  -v "$PWD/apps/processor/src:/src:ro" -v "$PWD/apps/processor/tests:/tests:ro" \
  "$TASK_IMAGE" -W error::RuntimeWarning -m unittest discover -s /tests/unit -p 'test_*.py'
```

Full production replay and exact research-label parity:

```bash
docker run --rm --pull=never --no-healthcheck --network none --cpus=4 --memory=3g \
  --entrypoint python3 -e PYTHONDONTWRITEBYTECODE=1 \
  -e PYTHONPATH=/src:/contracts:/work/scripts:/gt -e OPENBLAS_NUM_THREADS=1 \
  -v "$PWD/apps/processor/src:/src:ro" -v "$PWD/packages/contracts/src:/contracts:ro" \
  -v "$PWD/experiments/lab/reports/topic-trend-research:/work" \
  -v "$PWD/experiments/ground-truth:/gt:ro" "$TASK_IMAGE" \
  /work/scripts/run_subtrend_dedup.py --corpora full flat --seeds 42 43 44 \
  --variant production-duplicate-guard --merge-source production \
  --merge-emb .79 --merge-lex .25 --min-duplicate-share .50 --verify-research-parity \
  --out /work/results/subtrend-dedup-production-3seeds.json
```

For rejected ablations, choose `--merge-source research --anchor-priority closest`, their listed cosine thresholds, and omit `--min-duplicate-share` for the unguarded variant. Baseline replay omits all merge arguments. Production label caches are keyed by source, configuration, corpus file hashes, seed and kept-document order.

Cold resource benchmark:

```bash
docker run --rm --pull=never --no-healthcheck --network none \
  --cpus=4 --memory=3g --memory-swap=3g --entrypoint python3 \
  -e PYTHONDONTWRITEBYTECODE=1 -e PYTHONPATH=/src:/contracts:/work/scripts \
  -e OPENBLAS_NUM_THREADS=4 -e OMP_NUM_THREADS=4 -e MKL_NUM_THREADS=4 \
  -v "$PWD/apps/processor/src:/src:ro" -v "$PWD/packages/contracts/src:/contracts:ro" \
  -v "$PWD/experiments/lab/reports/topic-trend-research:/work" "$TASK_IMAGE" \
  /work/scripts/benchmark_subtrend.py --merge-source production \
  --out /work/results/subtrend-resource-production.json
```

`review_subtrend_merges.py --seed 42` (then 43/44) reproduces the satellite audits; select distinct `--out` paths. `summarize_subtrend_dedup.py` combines the stored baseline, production, audit and resource artifacts and returns nonzero if one of its 26 required checks fails. No service restart is needed to inspect these artifacts; this branch has not been deployed.
