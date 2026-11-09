# BERTrend Weak Signals experiment

This directory runs the upstream Streamlit Weak Signals demo on CPU. The source
checkout is ignored by Git; its revision is recorded in `UPSTREAM_REVISION`.
Local upstream changes are on `fix/sentence-embedding-cache`, based on that
revision. `patches/0001-sentence-embedding-cache.patch` preserves the source and
regression tests outside the ignored checkout; the changes are not committed.
No thesis service is connected or changed. LLM features are unconfigured.

## Start and stop

From this directory:

```bash
docker compose up -d --build
docker compose logs -f app
docker compose stop
```

Open <http://localhost:8501/?admin=true>. The service binds only to localhost and
runs in the background after `up -d`. It is limited to 2 CPUs; container RAM
and swap limits are unset, so it shares the host's available memory.
Data, model cache and reports persist in the ignored
`data/`, `cache/` and `output/` directories after stopping the service.

If the ignored upstream checkout is absent, restore it before building:

```bash
git clone https://github.com/rte-france/BERTrend.git upstream
git -C upstream checkout 60a640fc328d18dc28f6bfa0a6a48f360092daed
git -C upstream switch -c fix/sentence-embedding-cache
git -C upstream apply ../patches/0001-sentence-embedding-cache.patch
```

## Try the demo

The wrapper defaults to local embeddings, float32, multilingual MiniLM and the
English UI. The upstream English processing branch is used with its English
stopword removal disabled; this does not constitute complete Vietnamese NLP
support. BERTopic itself uses `language = "multilingual"` to preserve Vietnamese
characters in keywords. Paragraph splitting is disabled by default. Embedding batches are 16
documents, with a 128-token limit to match this model's intended context length.
Weak Signals requests sentence embeddings only; token-level analysis in other
upstream callers retains its original default. Sentence vectors are written to a
memory-mapped array under `data/cache/sentence_embeddings/`, with progress saved
after every completed batch. Identical requests share a file lock. The cache key
includes ordered text, actual model weights, tokenizer, prompts, sequence length,
batch size, dtype/device and library versions; changed inputs do not reuse an old
matrix. Model loading is still required to verify the cache identity.

If a run is interrupted, reload the app, select the same data, timeframe and
embedding settings, then click `Embed Documents` again. It resumes at the last
saved batch. A completed cache skips inference. Existing token-heavy caches are
not imported, and checkpoint errors are surfaced rather than silently ignored.
This bounds embedding intermediates; training/merging can still consume memory.
Time slices default to one day. Use at least three nonempty slices: upstream's
popularity date slider fails when merge history contains only one timestamp.

1. Open `Data Loading`. The synthetic 72-document fixture is selected initially.
   To switch data, clear `synthetic-smoke.jsonl` under `Data from server`, then
   select `vietnamese-recent-posts.jsonl` there instead.
2. Click `Embed Documents` and wait for completion.
3. Open `Model Training`, review the documents per time slice, then click
   `Train Models`. This revision trains and merges in the same action.
4. Open `Results Analysis` to inspect popularity, signal categories and Sankey
   topic matches. LLM signal interpretation requires separate provider setup.

Available local datasets:

- `vietnamese-full-posts.jsonl`: 65,605 usable items from the complete frozen
  66,817-record Kafka export, without sampling or date filtering. The existing
  BERTopic safe-text preprocessor merges 832 repeated item observations and
  excludes 80 empty-text items; the BERTrend conversion additionally excludes
  300 items without publication times. Original source proportions are retained.
  Publication dates span 2010-07-10 through 2026-11-04; inspect the timeframe
  before training because many historical daily slices have very few documents.
  `vietnamese-full-posts.manifest.json` records checksums, admission counts,
  source/day counts and preprocessing provenance; it is metadata, not input data.
  Dataset preparation did not execute an embedding or topic model.
- `synthetic-smoke.jsonl`: 72 Vietnamese synthetic documents, three themes and
  three days. Intended for a quick technical check only.
- `vietnamese-recent-posts.jsonl`: 1,133 prepared real documents published from
  2026-10-21 through 2026-11-04, taken from the existing BERTopic sample.
- `vietnamese-posts.jsonl`: 1,989 prepared real documents with publication times;
  includes older posts dating back to 2012. Use a bounded timeframe before
  embedding or training; sparse daily slices can fail to cluster.

The two smaller real files were converted from the prepared document export under
`../bertopic/output/20261105T093926411684Z-1a9b34ee/`.
Seven prepared documents without publication time or text were excluded.
`output/data-preparation.json` records the source and counts. This source is a
balanced exploratory sample, not a representative temporal benchmark. UTC
publication times are exported without timezone offsets to match the demo.
Titles are deliberately omitted because upstream deduplicates on title.

## Validation

Run tests inside Docker, preferably with the app stopped to avoid loading the
embedding model twice on a busy host:

```bash
docker compose run --no-deps app python -m pytest -q -s tests/test_demo.py bertrend/tests/services/embedding/test_sentence_cache.py
```

The tests render the actual Streamlit app and run embedding, per-day training,
merging, popularity calculation, classification and persistence on the fixture.
All three period models must exist; upstream's fitted flag alone is insufficient.
Each run creates a new `output/smoke-*/` directory with saved models and a summary.
The final image passed both tests on 2026-11-07, including preservation of
Vietnamese accents in keywords. See `output/validation.log`. The browser flow
was also exercised through embedding, training, popularity charts and signal lists.

On 2026-11-09 the patched image passed 21 tests, including interruption/resume,
duplicate-request locking, stale cache rejection, nonfinite output rejection,
sentence-vector equivalence against the original token-output path, the actual
embedding UI component and the complete 72-document temporal pipeline. The full
app renders separately; its translated segmented-control widget cannot be
serialized by AppTest on a second interaction, so the embedding button is tested
in isolation. Results: `output/sentence-embedding-tests.xml`.

A separate CPU check embedded the first 1,024 real documents in 39.02 seconds,
with 1,791.07 MiB peak process RSS (including imports/model) and a 1.5 MiB output
matrix. An identical request took 0.83 seconds with no repeated inference.
This check used a separate test container capped at 3 GiB; the app itself remains
uncapped. It did not embed all 65,605 documents or train topics on that subset.
Results: `output/sentence-embedding-memory.json`.

The image installs the Weak Signals dependency subset pinned from upstream's
lockfile, with CPU Torch. It does not install the optional prospective application
stack. The wrapper adds the multilingual model to the UI. The local upstream
branch changes the Weak Signals embedding mode and adds the resumable sentence
cache. `config/` contains the explicit local overrides.

## Interpretation limits

Keep upstream popularity and signal labels distinct from the thesis trend score
and lifecycle. Upstream derives `source` from URL domain; it does not count
independent creators or channels. The demo also does not account for thesis
collection coverage or snapshot semantics. Successful smoke tests establish
technical operation, not Vietnamese topic quality or trend accuracy.
Upstream also warns that MMR is skipped because its per-slice BERTopic instance
does not receive the encoder; c-TF-IDF keyword representations remain available.

Sources: [upstream repository](https://github.com/rte-france/BERTrend),
[paper](https://aclanthology.org/2024.futured-1.1/).
