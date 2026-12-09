# From raw observations to topics and trends

Reviewed against the v0.9.13 implementation on 2026-12-08. This guide replaces the v0.1/v0.2 walkthroughs. Its examples explain execution; they are not new measurements on a live database.

## 1. The whole path

```text
Scraper -> Kafka raw event -> accepted observation -> versioned document
        -> frozen selected population -> embeddings -> relevance filtering
        -> run clusters -> stable topics -> topic analysis
        -> trend detection/lifecycle -> trend analysis -> publication API
```

A **content item** is one post/video/article. An **observation** is one crawl of it. A **document** is its versioned analysis text. A **cluster** is a run-local grouping. A **topic** continues related discussion across runs. A **trend** is an attention episode with its own story and lifecycle. They are not interchangeable identifiers.

The Go Backend owns `pipeline_runs`, parameter snapshots and step attempts. The Python worker accepts a private job for one attempt of one step. The worker's HTTP acknowledgment is not a durable declaration that the pipeline has completed.

## 2. Run kinds and control

| Kind | Preprocessing steps | Purpose |
| --- | --- | --- |
| INGEST | SEAL_INPUT, STORE_OBSERVATIONS, EXTRACT_OCR, BUILD_DOCUMENTS | Read new retained raw events and derive documents |
| REPROCESS | SEAL_INPUT, EXTRACT_OCR, BUILD_DOCUMENTS | Rebuild from stored observations selected by last-seen window/source |
| EVALUATE | SEAL_INPUT | Evaluate existing documents at a selected time T |

When Processing is enabled, all three kinds then run the eight Processing steps below. When disabled, that stage is empty. [The Backend definition](../apps/server/internal/pipeline/model/run.go) is authoritative for step order.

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

Composition recipes can select different stored parts later. A rule change requires a preprocessing version change; a configured recipe or encoder change must remain visible in run parameters. See [data processing rules](trend-processing.md).

## 4. Processing

| Step | Current behavior | Main output |
| --- | --- | --- |
| SELECT_DOCUMENTS | Select current-version documents in the publication window; apply source/discovery filters, composition and optional deterministic source cap | `run_documents`, optional `composed_texts` |
| EMBED_DOCUMENTS | Reuse matching text/encoder vectors or call the configured local/Modal embedding provider | `document_embeddings`, query embeddings where needed |
| FILTER_OFF_QUERY | Evaluate configured keyword-query relevance after embedding; keep explicit excluded reasons | Run-document relevance and exclusion fields |
| CLUSTER_DOCUMENTS | Execute the configured strategy, describe clusters, record validity and optional map data | `run_clusters`, labels, optional `run_cluster_maps` |
| MATCH_TOPICS | Continue topic identity using the configured matcher and guards; track splits/joins and lineage | `topics`, `topic_assignments`, item membership |
| ANALYZE_TOPICS | When enabled, judge coherence/scope/domain and produce grounded names/summaries | `topic_analyses`, current topic analysis |
| EVALUATE_TRENDS | Count temporal evidence, detect attention and advance episode lifecycle | `topic_observations`, `trends`, `trend_observations` |
| ANALYZE_TRENDS | When enabled, analyze the episode story and supporting evidence | `trend_analyses`, trend analysis |

### Clustering is configurable

The checked-in Compose default is `valley_carve`: hybrid semantic/lexical graph features, macro grouping, density-valley refinement and story-fragment consolidation. HDBSCAN remains an alternative with its own reduction and cluster-selection settings. Both share cluster descriptions and downstream interfaces.

Distributed Spark graph clustering is implemented. Worker engine settings (`auto`, `spark`, `local`), Spark master and workload determine dispatch. Default local Spark execution does not prove multi-host execution. See [ADR-0042](adr/0042-two-scale-density-valley-graph-clustering.md), [ADR-0048](adr/0048-clustering-strategy-and-method-scoped-config.md) and [ADR-0050](adr/0050-spark-distributed-valley-carve-clustering.md).

### Matching is not just naming

The Compose default uses shared content-item evidence and continuation guards; centroid mode is also supported. Split clusters can retain lineage to a topic, absorbed topics are recorded, and unrelated discussion must not silently inherit an old story. Changing a generated title does not prove that the same event continued.

### Analysis modes

`none` skips topic/trend LLM analysis and ignores stored LLM judgments for detection; `topics_only` keeps topic analysis without trend briefings; `full` runs both. Embedding calls may still occur when analysis is disabled. Missing vectors are not synthesized by a documentation example or a cached-only assumption.

## 5. Detection and lifecycle

Detection compares the topic's current post activity with seasonal baseline slots and checks volume, independent channels, coverage and configured LLM scope/coherence gates. A sustained-event gate can also qualify an LLM-confirmed event with sufficient 24-hour evidence. The stored decision, gates and reason codes explain the result.

Lifecycle is separate. The Compose default v2 follows 24-hour attention share, records waves and uses confirmation/hysteresis before ending an episode. Story drift and explicit user decisions can also affect it. The [trend model](trend.md) explains the current states and limits.

## 6. History, visualization and publication

The admin web reads stored results, run attempts and logs from the Backend. The optional cluster map is a sampled display projection, not the space that decides topic/trend identity. [Cluster map behavior](run-cluster-map-validation.md) covers lineage, historical metadata and sampling limits.

Backtests have namespaces and frozen Processing parameters. They use the retained corpus and retrospective publication timestamps, not a causal replay of what was known at T. Source filters and seed-only selection do not change that limitation.

The Astro public site retrieves published content from `/api/public/v1`; the publication layer selects eligible results independently from the admin analytics API. Internal items, admin controls and a complete raw corpus are not made public merely by enabling the site.

## 7. How to verify a run

Inspect the final Backend run state, each step's attempts/counters and the corresponding stored outputs. For ingestion, reconcile accepted/rejected event counts and retained Kafka ranges. For Processing, inspect selected documents, clusters, matching lineage and trend observations. A `200` health response or accepted job is insufficient evidence.

Use the [Processor Docker test commands](../apps/processor/README.md#tests) for executable checks, [experiments](../experiments/ground-truth/README.md) for quality evaluation, and [deployment](../deploy/README.md) for startup. This documentation update starts no services and does not rerun quality benchmarks.
