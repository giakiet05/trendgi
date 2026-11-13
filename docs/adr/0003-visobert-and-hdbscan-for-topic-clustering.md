# ADR-0003: ViSoBERT, UMAP, and HDBSCAN for Vietnamese topic clustering

> Status: Superseded by [ADR-0012](0012-processing-bertopic-without-bertrend.md) (2026-11-12): ViSoBERT with mean pooling merged distinct topics; the encoder is multilingual-e5-large-instruct.<br>
> Original: Accepted · Date: 2026-10-13 (concise revision) · Governing SAD: [Sections 2 and 5](../03-architecture.md)

## Context

Short Vietnamese social posts contain slang and noise. Topic count changes over time, and unrelated posts should remain unclustered. The core pipeline must run locally while allowing model comparison for the thesis.

## Decision Drivers

Vietnamese social-text representation, unknown cluster count, explicit noise label, reproducible evaluation, and no mandatory embedding API fee.

## Considered Options

| Option | Advantage | Cost |
| :--- | :--- | :--- |
| ViSoBERT 768d → UMAP 5d → HDBSCAN | Local domain model, compact clustering space, no fixed topic count. | Model memory and projection/tuning time. |
| ViSoBERT → direct HDBSCAN | One fewer stage. | Density separation in 768 dimensions needs empirical proof. |
| Cloud embeddings + K-Means | No local model load. | API cost and forced assignment of noise; fixed `k`. |
| TF-IDF/LDA | Cheap baseline. | May miss short-text semantic similarity. |

## Decision

Default clustering pipeline:

1. Generate 768-dimensional ViSoBERT embeddings.
2. Reduce to five dimensions with UMAP (`cosine`, `n_neighbors=15`, `min_dist=0`, seed 42).
3. Cluster with HDBSCAN and noise label `-1`.

- Baseline: `min_cluster_size=15` and `min_samples=5`; tasks allow configuring the minimum down to three.
- Keep the embedding provider behind an interface for controlled comparisons.
- The pipeline supports local, variable-count topic discovery at the cost of compute and empirical tuning.

## Consequences

- The Processor needs bounded inference batches and a CPU fallback.
- Record model version, parameters, random seed, and fixture for each benchmark.
- A fixed seed improves repeatability but does not prove stable or accurate trends.
- The SRS Emerging threshold versus default cluster size remains open before lifecycle acceptance.

## Validation and Re-evaluation

Compare cluster quality, noise rate, runtime, and memory with labeled Vietnamese examples and simpler baselines at the SRS batch sizes. Revisit the stack if quality or the 60/180-second targets fail on the declared host.
