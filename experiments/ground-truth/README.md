# Topic ground-truth set

Labeled sample for measuring topic quality of the Processing stage
(processing-backlog.md (local reference: `docs/plans/processing-backlog.md`) section 1, v0.2.0 plan round 1).
Everything here is read-only on MongoDB and runs inside the deploy processor image, so no package is installed on the host.

## Sets

| Set | Reference run | Window | Documents |
| --- | --- | --- | --- |
| `sets/topic-labels-20261105` | `01a1d215-081e-7aa1-9cc4-33787e2f5ec8` (EVALUATE, preprocessing v2, `min_cluster_size=200`) | 2026-10-29 to 2026-11-05 UTC, 22,043 documents | 525 |

The reference run lived in the former dataset stack (database `trend_dataset`), which has been
retired; it only decided which documents were sampled. All 525 sampled documents exist in the
deploy database (`trend_detection`) under the same IDs, so the set scores deploy runs unchanged.

Files of a set:

- `manifest.json`: reference run, sampling plan, population and sample size per stratum.
- `sample.jsonl`: sampled IDs with stratum, sub-key, weight, query and reference topic.
- `labels.jsonl`: one label per `content_item_id` (stable across preprocessing versions).
- `annotations/batch-*.txt`: raw annotation lines, `n|CODE|detail|related|unsure|note`.
- `reports/<run-id>.json`: scores of a run.
- `texts.jsonl`, `review.csv`: raw post text for annotation and review; not committed.

## Who labeled it

The labels were assigned by an LLM (`claude-fable-5-2`), not by a human. The annotator saw the
title and text (first 600 characters), platform, author and publication date. It did not see the
query, cluster or stratum of a document.

Human review (2026-11-16): Kiệt reviewed 100 rows drawn uniformly at random from the 525
(`random.Random(20261116).sample`) and agreed with all 100 LLM labels (agreement 100/100; label mix
of the sample: 40 other_meaningful, 23 out_of_scope, 37 across the eight target topics). The review
was not blind: the sheet showed the LLM label next to the text, so the figure can overstate
agreement. The reviewer labels are in the `reviewer_label` column of `review.csv` (not committed).

Short and empty posts stay in the set on purpose. Processing never sees documents flagged
`empty_text`, `short_text`, `low_content`, `reply` or `bot_author`, and the scorer counts them as
not clustered: an excluded out-of-scope post costs nothing, an excluded target-topic post lowers
recall. The `excluded` and `short` strata exist to measure exactly these wrong exclusions.

## Sampling

Strata are disjoint and checked in this order:

1. `excluded/<source>`: removed from clustering by a junk flag (measures wrong exclusions).
2. `short/<source>`: `short_text` documents that are still eligible.
3. `expanded/<group>/<source>/<status>`: keyword-search results per target-topic group; finance is split into gold, stocks and crypto. About a quarter of each cell comes from reference-run outliers.
4. `seed/<source>/<status>`: seed-channel posts, clustered and outlier.

Inside a stratum, documents are drawn round-robin over a sub-key (query, reference cluster or
channel) in SHA-256 order of a fixed seed. `weight` estimates the population documents one sample
represents. `topic_topup` adds members until every reference topic has eight labeled documents;
those carry no weight because they depend on the reference clustering.

## Codebook

| Label | Meaning |
| --- | --- |
| `olympia` | Đường lên đỉnh Olympia: the 2026 final, contestants, reactions. |
| `france_unrest` | Protests, strikes and riots in France, including coverage that spans other European countries. |
| `iphone_duo` | The iPhone Duo: reviews, defects, prices as a subject, opinions. |
| `bigbang` | BIGBANG and its 2026 tour, in Vietnam or elsewhere. |
| `halloween` | Halloween in Vietnam: street festivities, costumes, events. |
| `organ_donation` | Organ and tissue donation, mainly the draft law for people under 18. |
| `finance` | Gold, stocks or crypto markets; `sub_label` is `gold`, `stocks`, `crypto` or `mixed`. |
| `california_fitness` | California Fitness & Yoga closures and the consequences for members and staff. |
| `other_meaningful` | Any other coherent subject of public interest (news, sports, entertainment, technology, history). |
| `out_of_scope` | `commerce` (ads, listings, recruitment, shop posts), `chitchat` (personal talk without a public subject) or `unclear` (no identifiable subject, empty text). |

Rules applied to edge cases:

- The label is the main subject, in any language.
- A personal opinion about a target topic belongs to that topic.
- Ads and sales posts are `out_of_scope` even when they mention a target topic; `related_label` records the topic.
- Halloween outside Vietnam, company earnings, central-bank rates, exchange rates and oil prices are `other_meaningful`, with `related_label` when a target topic is nearby.
- A thin caption is labeled by its hashtags when they identify the subject, otherwise `out_of_scope/unclear`.
- `unsure` marks documents the annotator could not decide confidently; they are excluded from every metric.

## Metrics

- Per topic: precision and recall against the cluster holding most of the topic, F1, clustered share and fragmentation (clusters holding at least 10% of the topic). `finance/mixed` is left out because it fits any finance cluster.
- Macro precision averages topics that have a cluster; macro recall and F1 average all topics.
- `junk_clustered`: out-of-scope documents that entered a cluster. `meaningful_unclustered` and `target_unclustered`: documents left without a cluster (outlier or excluded). The weighted rate uses the sampling weights and ignores top-up documents.
- ARI and NMI on target documents; all unclustered documents form one extra group.
- Off-query rate: keyword-search results whose label is not the topic of their query (the lenient rate accepts a matching `related_label`).

## Baseline (v0.1, deploy run `01a1d7d5`)

Run `01a1d7d5-d260-70ff-b3ff-bd0feb3c42c2` on the deploy database: EVALUATE at T = 2026-11-05T00:00Z
with the parameters of `deploy/processing.env` (`min_cluster_size=200`, `min_samples=5`, UMAP 10/5,
seed 42). 22,063 documents in the window, 20,234 eligible, 17,963 clustered into 26 topics.
460 labeled documents scored, 65 unsure excluded.

| Topic | Documents | Precision | Recall | F1 |
| --- | --- | --- | --- | --- |
| bigbang | 15 | 0.194 | 0.933 | 0.322 |
| california_fitness | 14 | 0.867 | 0.929 | 0.897 |
| finance_crypto | 10 | 0.833 | 1.000 | 0.909 |
| finance_gold | 16 | 0.882 | 0.938 | 0.909 |
| finance_stocks | 10 | 0.909 | 1.000 | 0.952 |
| france_unrest | 13 | 0.733 | 0.846 | 0.786 |
| halloween | 14 | 0.571 | 0.857 | 0.686 |
| iphone_duo | 19 | 0.731 | 1.000 | 0.844 |
| olympia | 19 | 0.792 | 1.000 | 0.884 |
| organ_donation | 31 | 1.000 | 0.710 | 0.830 |
| **macro** | | 0.751 | 0.921 | 0.802 |

- Partition on 161 target documents: ARI 0.856, NMI 0.928.
- Junk entering a cluster: 70 of 92 (weighted 0.779). Junk share among clustered labeled documents: 0.182.
- Meaningful documents without a cluster: 53 of 368 (weighted 0.135); target documents: 13 of 168 (weighted 0.160).
- Off-query among keyword results: 0.325 (lenient 0.202); Threads 0.527, TikTok 0.262, YouTube 0.156.
- Excluded stratum: 11 of 26 documents are meaningful (`bot_author` 5 of 5, `low_content` 4 of 9, `reply` 2 of 4, `empty_text` 0 of 8).
- Short-text stratum: 0 of 17 documents are meaningful.

Per-topic numbers rest on 10 to 31 documents each, so differences of a few points are within noise.

### Historical run `01a1d215` (retired dataset stack)

The set was sampled from this run; its database is offline, so the run cannot be scored again.
The report is kept in `reports/`. Same parameters and seed, 22,043 documents in the window,
20,214 eligible, 16,964 clustered into 28 topics.

| Metric | `01a1d215` (dataset) | `01a1d7d5` (deploy) |
| --- | --- | --- |
| Macro precision / recall / F1 | 0.814 / 0.914 / 0.852 | 0.751 / 0.921 / 0.802 |
| bigbang precision / F1 | 0.667 / 0.778 | 0.194 / 0.322 |
| ARI / NMI | 0.847 / 0.922 | 0.856 / 0.928 |
| Junk entering a cluster (weighted) | 0.748 | 0.779 |
| Meaningful without a cluster (weighted) | 0.218 | 0.135 |

What changed between the two runs:

- The populations differ by 20 eligible documents (the deploy Kafka topics hold more events than
  the export). Both runs exclude the same 1,829 flagged documents. The deploy run also created
  every embedding anew, because the new database had no stored vectors.
- The bigbang drop is one merge. The old run kept a bigbang cluster (`4ed1a954`) apart from a
  generic small-talk cluster (`a1a75c28`, keywords "có, mình, không", 86% junk). In the deploy run
  both, plus former outliers, form one cluster of 3,593 documents (`200abaa4`, keywords
  "bigbang, có, diễn"; 2,098 of its members are seed-channel posts). Of the 85 sampled documents
  now in `200abaa4`, 32 came from the small-talk cluster, 24 from the bigbang cluster, 28 were
  outliers and 1 came from another cluster.
- The flower-shop cluster stayed separate (`012fc77b` then, `d532f564` now, 312 documents).
- The nine other target-topic clusters map one to one. Among general-news clusters two more pairs
  merged (`663a66b8` + `824aa5a3` into real estate `6151b09c`; `d87d2a67` + `faacafdf` into
  business `4ca3b3e1`) and a traffic cluster (`23c9fe99`) appeared: 28 - 3 + 1 = 26 topics.

The merge is a knife-edge decision of the full refit, not a parameter or seed difference.
Clustering the stored deploy vectors again reproduces the run exactly (26 clusters, 2,271 outliers,
bigbang cluster of 3,593). Removing 20 random documents out of 20,234 (three draws) gave 26 to 28
clusters and 2,323 to 2,575 outliers; in one draw bigbang separated again (1,099 documents), in two
it stayed merged. A 0.1% change of the input is enough to flip it, so single-run differences of
this kind are instability of the method. Which of the two input changes (20 extra documents,
embeddings created anew) flipped it between the two runs cannot be told with the old database offline.

## Input gate (v0.2 round 1)

Two changes before clustering: `short_text` joins the excluding flags, and keyword-search results
whose centered cosine to their query is below `PROCESSING_QUERY_RELEVANCE_MIN` skip clustering
(`apps/processor/src/trend_processor/processing/relevance.py`).

### Choosing the score and threshold

The score and the threshold were first chosen offline. Those query vectors were encoded with a
wrong prompt: `docker run --env-file` keeps the single quotes around `EMBEDDING_PROMPT`, while
Compose strips them. Cosine between the wrong and the right query vectors is 0.96 to 0.99. The
comparison below uses the wrong vectors; the threshold check after it uses the vectors the deploy
run stored (right prompt).

213 labeled, sure documents were found only by keyword search: 137 on the topic of their query,
76 off it (49 junk, 26 other meaningful).

| Score (wrong query prompt) | AUC on vs off | Off-query caught when 5% of on-query is lost |
| --- | --- | --- |
| Raw cosine | 0.845 | 38 of 76 (21% of the population dropped) |
| Centered cosine (minus the window mean) | 0.852 | 43 of 76 (29%) |
| Margin to the best other topic | 0.805 | 36 of 76 |
| Rank within the query | 0.762 | 26 of 76 |

Raw cosines sit between 0.87 and 0.98, so a raw threshold is fragile; the centered score is used.

With the right query vectors (210 documents after `short_text` is excluded: 137 on, 73 off), the
centered score has AUC 0.850:

| Threshold | On-query dropped | Off-query dropped (junk) | Weighted on-query loss | Weighted off-query caught | Population dropped |
| --- | --- | --- | --- | --- | --- |
| 0.10 | 2 / 137 | 20 / 73 (18 / 46) | 0.005 | 0.307 | 1,128 / 7,730 |
| 0.15 | 3 / 137 | 28 / 73 (23 / 46) | 0.007 | 0.398 | 1,469 / 7,730 |
| **0.21** | 6 / 137 | 35 / 73 (29 / 46) | 0.017 | 0.519 | 1,803 / 7,730 |
| 0.27 | 6 / 137 | 40 / 73 (30 / 46) | 0.017 | 0.663 | 2,037 / 7,730 |
| 0.35 | 7 / 137 | 44 / 73 (32 / 46) | 0.018 | 0.676 | 2,338 / 7,730 |

0.21 stays the deploy value. From 0.21 to 0.30 no further on-query document is lost and at most
five more off-query ones are caught, which is within the noise of this set. The threshold was
chosen on the set it is scored on, so all numbers here are optimistic.

### Effect on clustering

Measured offline first: the stored deploy vectors at T = 2026-11-05 were clustered with the code of
the gate, read-only, and scored like `evaluate.py` (query vectors with the wrong prompt, so the gate
removed 1,938 documents instead of 1,803). Clustering is unstable (see above), so every
configuration ran on the full window and with 20 random documents removed (two or three draws);
ranges are min to max. The current configuration reproduces run `01a1d7d5` exactly (macro F1 0.802).

| Configuration | Runs | Clusters | Macro F1 | Macro precision | Junk clustered (weighted) | Target unclustered |
| --- | --- | --- | --- | --- | --- | --- |
| Current (`min_cluster_size` 200) | 1 | 26 | 0.802 | 0.751 | 0.779 | 13 / 168 |
| + `short_text`, 200 | 4 | 27-30 | 0.804-0.839 | 0.756-0.786 | 0.709-0.775 | 13 / 168 |
| + gate 0.21, 200 | 4 | 19-27 | 0.649-0.764 | 0.694-0.807 | 0.259-0.338 | 26-38 / 168 |
| + `short_text`, 150 | 3 | 30-34 | 0.800-0.811 | 0.745-0.760 | 0.760-0.780 | 13 / 168 |
| **+ gate 0.21, 150** | 3 | 29-36 | **0.821-0.842** | **0.785-0.811** | **0.332-0.334** | 15-17 / 168 |
| + gate 0.21, 100 | 3 | 38-49 | 0.836-0.870 | 0.807-0.851 | 0.264-0.332 | 15-16 / 168 |

- The gate cuts junk entering a cluster from about 0.78 to 0.33 (weighted); the junk share of
  clustered labeled documents falls from 0.14-0.18 to 0.08.
- With `min_cluster_size` 200 the gate dissolves California Fitness (218 documents) and France
  unrest (360): only 4 labeled target documents are gated, but both clusters needed off-query posts
  to reach 200. At 150 both come back (F1 0.81 and 0.88).
- 150 is the deploy value. 100 scores slightly higher but adds about ten small general clusters and
  varies more between draws.
- bigbang stays unstable (F1 0.47 to 0.88): its junk is seed-channel small talk, which the query
  gate does not touch.

### Deploy run `01a1d95c` (record)

Run `01a1d95c-0899-72d8-bd8e-cb88bd660935`: EVALUATE at T = 2026-11-05T00:00Z on the deploy stack
with `min_cluster_size` 150 and `query_relevance_min` 0.21. 20,217 eligible documents, 1,803
removed by the gate, 18,414 clustered into 31 topics (26 matched to run `01a1d7d5`, 5 new),
2,311 outliers. It falls inside the offline range.

| Metric | `01a1d7d5` (v0.1) | `01a1d95c` (gate) |
| --- | --- | --- |
| Macro precision / recall / F1 | 0.751 / 0.921 / 0.802 | 0.798 / 0.893 / 0.826 |
| ARI / NMI | 0.856 / 0.928 | 0.804 / 0.903 |
| Junk entering a cluster (weighted) | 0.779 | 0.335 |
| Junk share of clustered labeled documents | 0.182 | 0.083 |
| Meaningful without a cluster (weighted) | 0.135 | 0.174 |
| Target without a cluster | 13 / 168 | 19 / 168 |

| Topic | F1 v0.1 | F1 gate |
| --- | --- | --- |
| bigbang | 0.322 | 0.583 |
| california_fitness | 0.897 | 0.769 |
| finance_crypto / gold / stocks | 0.909 / 0.909 / 0.952 | 0.909 / 0.909 / 0.952 |
| france_unrest | 0.786 | 0.846 |
| halloween | 0.686 | 0.686 |
| iphone_duo | 0.844 | 0.844 |
| olympia | 0.884 | 0.974 |
| organ_donation | 0.830 | 0.784 |

The gain is mostly precision and much less junk in clusters. The price is recall: six more target
documents have no cluster (gated or outliers), mainly in California Fitness and organ donation.

## Seed noise (v0.2, lab baseline of 15/11/2026)

`trend-processor lab` (see Commands) replays run `01a1d95c` on a copy of the deploy database. Seed 42
reproduces the deploy run exactly (0.798 / 0.893 / 0.826, junk 0.335, 31 clusters). Five UMAP seeds
with the same configuration (document v2, query gate 0.21, `min_cluster_size` 150, `min_samples` 5):

| seed | precision | F1 | junk weighted | clusters | bigbang precision |
|---|---|---|---|---|---|
| 42 | 0.798 | 0.826 | 0.335 | 31 | 0.42 |
| 43 | 0.817 | 0.846 | 0.266 | 36 | 0.64 |
| 44 | 0.772 | 0.810 | 0.406 | 31 | 0.33 |
| 45 | 0.836 | 0.855 | 0.231 | 37 | 0.67 |
| 46 | 0.801 | 0.824 | 0.410 | 30 | 0.29 |
| **mean ± sd** | **0.805 ± 0.024** | **0.832 ± 0.018** | **0.330 ± 0.081** | 33 | |

Recall (0.899 ± 0.003), target unclustered (0.112 ± 0.003), ARI (0.807 ± 0.002) and NMI
(0.905 ± 0.002) barely move. Precision, F1 and junk move a lot, almost entirely through one cluster:
depending on the seed, the bigbang posts are clustered with or apart from generic chit-chat.

Consequences:
- A change that moves macro F1 by less than about 0.02, or junk by less than about 0.08, is within
  seed noise. Compare experiments on the mean of the five seeds, never on one run.
- The gate run above (0.826 vs 0.802) was a single seed; its F1 gain is about one standard deviation.
  Its junk reduction (0.779 → about 0.33) is far outside the noise and stands.

## Document v3 (v0.2 round 2, 15/11/2026)

Document v3 drops boilerplate lines from YouTube descriptions (links, contacts, calls to subscribe)
and cuts every part to a character cap within a 1,450-character budget (e5 reads 512 tokens; the
tokenizer averages 3.6 characters per token on Vietnamese, p10 2.9). It changed the text of 1,793
of 22,063 documents in the window, almost all YouTube (1,579 with boilerplate removed, 983 cut).
Built with `lab build --version v3`, embedded on Modal, five seeds:

| experiment | P | R | F1 | junk weighted | target unclustered | ARI |
|---|---|---|---|---|---|---|
| baseline v2 | 0.805 ± 0.024 | 0.899 ± 0.003 | 0.832 ± 0.018 | 0.330 ± 0.081 | 0.112 ± 0.003 | 0.807 ± 0.002 |
| v3 | 0.786 ± 0.022 | 0.893 ± 0.004 | 0.816 ± 0.017 | 0.381 ± 0.069 | 0.107 ± 0.008 | 0.810 ± 0.008 |

Every difference is within one standard deviation of seed noise. Most of the F1 gap is bigbang
(merged with chit-chat in 4 of 5 v3 seeds against 3 of 5 for v2) and France unrest precision
(0.835 → 0.735); iPhone Duo (0.841 → 0.856) and organ donation (0.784 → 0.803) moved up. v3 does not
measurably help topics, so the worker stays on v2; v3 remains the base for the transcript experiment,
which needs the length budget because transcripts are long.

## Transcripts (v0.2 round 2, 15/11/2026)

The deploy database held only 6 observations with a transcript: the 66k data was crawled before
transcript enrichment (07/11), and the backfill file was never imported (replaying it through Kafka
is ignored because its event IDs are already stored). `lab import-transcripts` added the backfill
(`experiments/transcripts/output/dataset-with-transcripts-tiktok-headless-20261109`) to the lab as
synthetic observations: 12,200 successful transcripts, 11,660 items. Document v3 then cleans subtitle
cues (`[âm nhạc]`, `>>`, repeated lines) and keeps at most 600 transcript characters. In the window
4,978 documents gained a transcript (re-embedded) and 230 more passed the junk filters (short_text
303 → 153, low_content 599 → 390).

| experiment | P | R | F1 | junk weighted | target unclustered | ARI | NMI |
|---|---|---|---|---|---|---|---|
| baseline v2 | 0.805 ± 0.024 | 0.899 ± 0.003 | 0.832 ± 0.018 | 0.330 ± 0.081 | 0.112 ± 0.003 | 0.807 ± 0.002 | 0.905 ± 0.002 |
| v3 | 0.786 ± 0.022 | 0.893 ± 0.004 | 0.816 ± 0.017 | 0.381 ± 0.069 | 0.107 ± 0.008 | 0.810 ± 0.008 | 0.902 ± 0.003 |
| v3 + transcripts | 0.782 ± 0.009 | 0.916 ± 0.003 | 0.818 ± 0.004 | 0.347 ± 0.057 | 0.098 ± 0.005 | 0.841 ± 0.007 | 0.929 ± 0.004 |

Transcripts clearly improve the partition: recall +0.02, ARI +0.03 and NMI +0.025, each many times
the seed deviation, and fewer target documents stay unclustered. Per topic, France unrest rises from
0.79 to 0.90 F1 and the finance topics reach full recall. Macro precision does not improve because
bigbang now merges with chit-chat in every seed (bigbang F1 0.39); that is a clustering problem for
cluster merging and `min_cluster_size` tuning, not an input problem. Seed variance also drops sharply
(F1 sd 0.004).

## HDBSCAN parameters (v0.2 round 3, 15/11/2026)

Document v3 with transcripts, five seeds per configuration, UMAP cached (`experiments/lab/runs/t7-*`):

| configuration | P | R | F1 | junk weighted | target unclustered | ARI | clusters | bigbang P |
|---|---|---|---|---|---|---|---|---|
| base (`min_cluster_size` 150, `min_samples` 5, eom) | 0.769 ± 0.013 | 0.914 ± 0.006 | 0.811 ± 0.009 | 0.357 ± 0.057 | 0.098 | 0.840 | 28.8 | 0.25 |
| `min_cluster_size` 100 | **0.804 ± 0.017** | 0.912 ± 0.007 | **0.841 ± 0.016** | 0.279 ± 0.120 | 0.096 | 0.837 | 40.6 | 0.56 |
| `min_cluster_size` 200 | 0.769 ± 0.013 | 0.914 ± 0.006 | 0.811 ± 0.009 | 0.331 ± 0.001 | 0.098 | 0.840 | 24.8 | 0.25 |
| `min_samples` 2 | 0.770 ± 0.013 | 0.914 ± 0.006 | 0.811 ± 0.011 | 0.359 ± 0.056 | 0.096 | 0.839 | 28.6 | 0.24 |
| `min_samples` 10 | 0.769 ± 0.014 | 0.914 ± 0.006 | 0.811 ± 0.009 | 0.357 ± 0.057 | 0.098 | 0.840 | 29.2 | 0.24 |
| `min_samples` 20 | 0.768 ± 0.009 | 0.914 ± 0.006 | 0.811 ± 0.007 | 0.382 ± 0.071 | 0.098 | 0.840 | 27.2 | 0.25 |
| leaf, `min_cluster_size` 150 | 0.839 ± 0.019 | 0.778 ± 0.032 | 0.766 ± 0.022 | 0.207 ± 0.078 | 0.217 | 0.611 | 41.6 | 0.73 |
| leaf, `min_cluster_size` 100 | 0.860 ± 0.031 | 0.616 ± 0.054 | 0.672 ± 0.032 | 0.181 ± 0.080 | 0.306 | 0.408 | 59.2 | 0.83 |

- `min_samples` has no effect in this range. `min_cluster_size` 200 only removes a few small clusters.
- `min_cluster_size` 100 raises precision and F1 by about 0.03 (two to three standard deviations) at the
  same recall: bigbang is separated from chit-chat in more seeds (precision 0.25 → 0.56). Junk is lower on
  average but varies a lot between seeds.
- Leaf selection isolates bigbang best and lets the least junk in, but splits target topics: recall falls
  to 0.78 / 0.62 and a fifth to a third of target documents end unclustered. Not usable as is.

## Trend label scorer (v0.8 section 3.17)

`sets/trend-labels-20261127` (14 trend labels + `noise`, whole v3 corpus) is scored by
`evaluate_trends.py` / `trend_scoring.py`; `evaluate.py` keeps scoring the old set. A whole backtest
series is scored at once: each run's population is the labeled documents in its `run_documents` (a
present document without a topic assignment is unclustered), `unsure` documents are dropped, and
(run, document) pairs are pooled over the series.

- Per label, against its **main topic** (the topic with most of its pairs, chosen like `topic_scores`):
  coverage (gom về), purity (độ thuần), fragments (topics holding ≥ 10%).
- Each stored trend **tracks** the most common trend label of its topic in the opening run when that
  label has ≥ 3 documents there and either a ≥ 20% share of the topic or ≥ 50% of its own documents in
  the run. Detection of a label is the first trend tracking it (any topic, not only the main topic),
  delay from the onset in `expectations.json`.
- Global: % of expectation checks met (`expectations.json`, the brief's section 6), false
  positives (stored trends that track no label), ARI/NMI on trend pairs.
- `trend_scoring.compare(baseline, candidate)` applies the decision rule: + X points, no label that met
  all checks loses one, false positives up by at most Y (`x_points`, `y_false_positives`).
- `sets/benchmark-66k-v2` holds the same posts with the reviewed labels used since v0.9.14; its reports are not
  comparable with those of `trend-labels-20261127`.
- `sets/benchmark-66k-v3` keeps those labels and follows the ten topic rules: names of whole events, `expected_trends`
  (trends one topic may open) instead of `expected_waves`, more `known_extra_events`, and `required_facets`, which is
  not measured for a series that ran without facets. Scores of v2 and v3 are not comparable.
- `sets/benchmark-prod-v1` covers the prod window, which has no label per post. `evaluate_events.py` scores a series
  against its list of events: topics per event, duplicate trends, forbidden merges. See its `REPORT.md`.
- Since the pipeline overhaul a topic that heats up again opens a new trend. Several trends of one topic that track
  the same label count as one detection, and each trend that tracks nothing is one false positive.
- `--kept-only` leaves out the posts FILTER_OFF_QUERY excluded. Without it they count as unclustered, which lowers
  coverage.
- Two series that select posts differently are scored on one population: `--dump-population pop.jsonl` on the first,
  then `--population-file pop.jsonl --population-mode intersect` on the second.
- Lab runs (`--runs-file`) have no stored trends unless `--trend-namespace` is given; detection checks
  then count as not measured and leave the denominator, so compare lab numbers with lab numbers only.

## Commands

Run from the repository root. Database commands need the deploy stack (`deploy/`, see `deploy/README.md`,
profile `processor`) to be up. The MongoDB URI (`PROCESSOR_MONGODB_URI`) is read from `deploy/.env` inside the
container and never appears on the command line.

Experiments in the lab (copy of the deploy data in the `lab-mongo` service, profile `lab`):

```bash
experiments/lab/lab.sh snapshot        # copy the processing input from trend_detection into the lab
experiments/lab/lab.sh import-transcripts   # add the transcript backfill to the lab copy
experiments/lab/lab.sh build --base-run <run-id> --version v3   # build another document version in the lab
experiments/lab/lab.sh run --base-run 01a1d95c-0899-72d8-bd8e-cb88bd660935 --name <experiment> \
  --seeds 42,43,44,45,46 [--set min_cluster_size=120 ...]   # replay, score and print the summary
experiments/lab/lab.sh summary         # summary table of every experiment under experiments/lab/runs/
```

```bash
# gt: a tool without database access; gtdb: a shell command with PROCESSOR_MONGODB_URI set.
gt() { docker run --rm --user "$(id -u):$(id -g)" -e PYTHONDONTWRITEBYTECODE=1 -v "$PWD/experiments/ground-truth:/work" -w /work --entrypoint python deploy-processor "$@"; }
gtdb() { docker run --rm --user "$(id -u):$(id -g)" -e PYTHONDONTWRITEBYTECODE=1 --network deploy_backend --env-file deploy/.env -v "$PWD/experiments/ground-truth:/work" -w /work --entrypoint sh deploy-processor -c "$1"; }

# Unit tests (sampler, scorer, annotation parser)
gt -m unittest test_sampling test_scoring test_summarize test_trend_scoring

# New sample from a reference run (never overwrites an existing set)
gtdb 'python export_sample.py --mongodb-uri "$PROCESSOR_MONGODB_URI" --database trend_detection --run-id <run-id> --output sets/<set>'

# Blind view for annotation, then merge annotations into labels.jsonl and review.csv
python3 experiments/ground-truth/view.py experiments/ground-truth/sets/<set>/texts.jsonl 1 60
gt build_labels.py sets/<set> --annotator <name>

# Score a backtest series against the trend label set (or: experiments/lab/lab.sh trends --series <name>)
gtdb 'python evaluate_trends.py --mongodb-uri "$PROCESSOR_MONGODB_URI" --database trend_detection --labels sets/trend-labels-20261127 --series bt-66k-v07r8'

# Score a run that evaluates the same T as the set
gtdb 'python evaluate.py --mongodb-uri "$PROCESSOR_MONGODB_URI" --database trend_detection --run-id <run-id> --labels sets/<set>'
```
