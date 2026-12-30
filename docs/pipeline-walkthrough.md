# From raw observations to topics and trends

Processing steps reviewed on 2026-12-29 against v0.9.30 (ADR-0056, ADR-0060 to ADR-0062). The shorter Vietnamese guide with flowcharts is [how-it-works](how-it-works/README.md). This guide replaces the v0.1/v0.2 walkthroughs. Its examples explain execution; they are not new measurements on a live database.

## 1. The whole path

```text
Scraper -> Kafka raw event -> accepted observation -> versioned document
        -> frozen selected population -> embeddings -> relevance filtering
        -> run clusters -> topics -> topic text and labels
        -> open trends -> follow and end trends -> publication API
```

A **content item** is one post/video/article. An **observation** is one crawl of it. A **document** is its versioned analysis text. A **cluster** is a run-local grouping. A **topic** is one story, with an identity written once. A **trend** is one hot period of a topic: numbers and a status, no text of its own. They are not interchangeable identifiers.

The Go Backend owns `pipeline_runs`, parameter snapshots and step attempts. The Python worker accepts a private job for one attempt of one step. The worker's HTTP acknowledgment is not a durable declaration that the pipeline has completed.

## 2. Run kinds and control

| Kind | Preprocessing steps | Purpose |
| --- | --- | --- |
| INGEST | SEAL_INPUT, STORE_OBSERVATIONS, EXTRACT_OCR, BUILD_DOCUMENTS | Read new retained raw events and derive documents |
| REPROCESS | SEAL_INPUT, EXTRACT_OCR, BUILD_DOCUMENTS | Rebuild from stored observations selected by last-seen window/source |
| EVALUATE | SEAL_INPUT | Evaluate existing documents at a selected time T |

When Processing is enabled, all three kinds then run the nine Processing steps below. When disabled, that stage is empty. [The Backend definition](../apps/server/internal/pipeline/model/run.go) is authoritative for step order.

Only one pipeline run is active at a time. Pause takes effect at a step boundary; resume dispatches the next step. Cancel signals the active worker job. Failed/unknown runs can be retried with a new attempt over sealed input. A worker restart can lose the in-memory job; the Backend records that uncertainty rather than treating it as success.

## 3. Preprocessing

### SEAL_INPUT

Freeze the evaluation time and input range. INGEST seals half-open Kafka offsets; REPROCESS seals criteria; EVALUATE seals T. Retries reuse this selection rather than discovering a different window halfway through recovery.

### STORE_OBSERVATIONS

Validate the shared raw contract, persist observations and recompute stable item summaries. Contract failures have rejection counters and Kafka coordinates. An accepted item is not rejected for low engagement, age or short text. Repeated crawls add observations; replaying the same coordinates does not create another item.

For example, crawling the same article on two days produces one item and two observations. It is not two new articles in the second day's publication window.

### EXTRACT_OCR

When configured, extract text from archived images through the OCR provider and cache it by media/engine identity. Unavailable media or disabled OCR remains explicit. OCR is enrichment, not permission to replace the raw post.

### BUILD_DOCUMENTS

Construct documents for the code's current preprocessing version (`v3`). Store text-part provenance and junk flags. The latest observation supplies title/text; supported older successful transcript reuse is recorded. Raw observations remain unchanged.

Hashtags a channel puts on at least half of its posts are removed from its texts, and so are lines printed on most of its images. Both are counted on the channel's newest 500 posts, one observation per post, not on its whole history (`documents.channel_history_posts`). When MongoDB stops answering, the step waits and repeats the interrupted read or write for up to 10 minutes (`documents.mongo_wait_minutes`), then fails with `MONGO_UNAVAILABLE`.

Composition recipes can select different stored parts later. A rule change requires a preprocessing version change; a configured recipe or encoder change must remain visible in run parameters. See [data processing rules](trend-processing.md).

## 4. Processing

| Step | Behavior | Main output |
| --- | --- | --- |
| SELECT_DOCUMENTS | Posts of the 7-day window, current preprocessing version, without junk flags; source and discovery filters. No per-source cap | `run_documents`, optional `composed_texts` |
| EMBED_DOCUMENTS | Reuse stored vectors; send the rest to Modal in 4 parallel calls | `document_embeddings`, `query_embeddings` |
| FILTER_OFF_QUERY | Drop keyword-search posts whose centred cosine to the query is under 0.21 | `run_documents.excluded_reason` |
| CLUSTER_DOCUMENTS | HDBSCAN on centred vectors after UMAP; at least 100 posts per cluster; optional map | `run_clusters`, `run_cluster_maps` |
| MATCH_TOPICS | Drop clusters that are foreign, not one story, or advertising; join the rest to an existing topic or create one. Cluster the leftover posts once more and judge those clusters the same way | `topics`, `topic_assignments`, `run_clusters.decision` |
| REVIEW_TOPICS | Ask whether a topic still holds its founding story, and whether two topics are one or one is inside the other; take down or merge | `topic_checks`, `topics.removed` |
| ANALYZE_TOPICS | Write the identity of a confirmed topic once, keep its text current, label sentiment and risk, score keywords. Review new topics, merge those with one name, divide large events into facets | `topics.analysis`, `topics.facets`, `topic_analyses`, `topic_checks`, `keyword_proposals` |
| DETECT_TRENDS | Store the 24-hour numbers of every topic and open a trend on the hot ones | `topic_observations`, `trends` |
| UPDATE_TRENDS | Move the trends that were already open: rising, falling, ended | `trends`, `topic_observations` |

Every threshold is on the processing configuration page and is copied into the run. Design and reasons: [ADR-0056](adr/0056-topic-centred-pipeline.md) and [the overhaul notes](pipeline-overhaul-1/README.md).

### LLM on and off

`analysis_mode: full` asks the model once per cluster in MATCH_TOPICS, once per topic and once per similar pair in REVIEW_TOPICS, and several times per written topic in ANALYZE_TOPICS. All calls: [llm-calls.md](how-it-works/pipeline/llm-calls.md). `none` makes no LLM call: a cluster continues a topic only by shared posts, topics have no written text, and a trend also needs growth to open. The public site shows only topics with text. Exact prompts: [llm-calls.md](pipeline-overhaul-1/llm-calls.md).

When a call fails, the cluster joins a topic by the shared-post rules or is skipped until the next run; it never becomes a new topic.

## 5. Trends

A trend opens on 40 posts, 10 channels and 3 platforms in 24 hours. It ends after 8 consecutive runs under 20 posts, or when the topic is hidden, taken down or merged. If the topic heats up later, a new trend opens. The [trend model](trend.md) has the full rules, including what happens when a platform stops being crawled.

## 6. History, visualization and publication

The admin web reads stored results, run attempts and logs from the Backend. The optional cluster map is a sampled display projection, not the space that decides topic/trend identity. [Cluster map behavior](run-cluster-map-validation.md) covers historical metadata and sampling limits. Documents, clusters and map of a live run are deleted 7 days after it finished, unless the run is pinned.

Backtests have namespaces and frozen Processing parameters. They use the retained corpus and retrospective publication timestamps, not a causal replay of what was known at T. Source filters and seed-only selection do not change that limitation.

The Astro public site retrieves published content from `/api/public/v1`; the publication layer selects eligible results independently from the admin analytics API. Internal items, admin controls and a complete raw corpus are not made public merely by enabling the site.

## 7. How to verify a run

Inspect the final Backend run state, each step's attempts/counters and the corresponding stored outputs. For ingestion, reconcile accepted/rejected event counts and retained Kafka ranges. For Processing, inspect selected documents, the decision on each cluster and the topic observations. A `200` health response or accepted job is insufficient evidence.

Use the [Processor Docker test commands](../apps/processor/README.md#tests) for executable checks, [experiments](../experiments/ground-truth/README.md) for quality evaluation, and [deployment](../deploy/README.md) for startup. This documentation update starts no services and does not rerun quality benchmarks.
