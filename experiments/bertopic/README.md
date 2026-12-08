# BERTopic experiment

Open the Vietnamese experiment notebook from this directory:

```bash
uv run jupyter lab bertopic.ipynb
```

Select the project's `.venv` Python kernel. Restart the kernel and run cells in
order after reopening the notebook. The encoder is
`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, using normalized
sentence embeddings on CPU without fine-tuning. The first run may download the
model; clustering quality still needs evaluation on real data.

The default input is `data/samples/raw-posts.sample-2000.jsonl`: a reproducible
reservoir sample of 500 observations per source (seed 42). The notebook creates it
from the full export if absent and verifies its companion manifest checksum on
reuse. This balanced sample is for fast technical checks, not temporal evaluation
or a guarantee that all eight target topics are present. Source records remain
unchanged. Existing sample artifacts are never overwritten.

The full input is `data/kafka-dataset-20261104T133331Z/raw-posts.jsonl`:
66,817 raw Kafka records frozen on 2026-11-04. The same directory contains
`raw-threads.jsonl` (21,570), `raw-tiktok.jsonl` (9,708),
`raw-youtube.jsonl` (7,536), and `raw-news.jsonl` (28,003). Choose one of these
files in `DATA_PATH` to test a single source. Set `DATA_PATH = None` for the
48-document synthetic smoke test.

`manifest.json` records frozen Kafka offsets, counts, file sizes, and SHA-256
checksums. The export preserves repeated observations and any test records still
retained in Kafka. Notebook input preparation selects the latest observation per
source/item within the loaded data before embedding, preserving its other
observations. This dataset has not been labeled as ground truth.
Image references remain in the events; image bytes remain in MinIO.

See [the preprocessing procedure](../../docs/research/preprocessing.md). Safe cleanup
normalizes NFC/spacing, preserves paragraphs and meaning, and retains nonempty
short posts. HTML is parsed only for explicitly configured `HTML_TEXT_FIELDS`.
No advertising removal, engagement filtering, LLM, or OCR is performed. Each run
saves `preprocessing.json` and `preprocess_examples.jsonl` alongside prepared
documents. Stop after notebook section 3 to inspect preprocessing without loading
the model. Token-length diagnostics are added when the embedding cell runs.

Set `DATA_PATH = FULL_DATA_PATH` to return to the complete dataset. The default
`MIN_CLUSTER_SIZE=20` is for the small sample; the previous full-data experiment
used 500. Plots are disabled by default to reduce memory usage.

To use collected or external data, set `DATA_PATH` in the configuration cell to
`data/raw-posts.jsonl`, another JSONL/JSON file, or a CSV with a header. Raw scraper
events and flat text datasets are supported. Set `TEXT_FIELDS` for custom columns.
The notebook does not connect to Kafka or start a scraper.

Embeddings are cached under `data/embedding-cache/`. Every complete run gets a
new directory under `output/`, containing frozen input, configuration, topic and
document assignments, and optional standalone HTML charts. These directories and
the original notebook backup in `.backups/` are ignored by Git.

To use an instruct-style encoder, set `MODEL_ID` and `MODEL_PROMPT`, e.g.
`intfloat/multilingual-e5-large-instruct` with
`"Instruct: Identify the main topic or event of the given Vietnamese text\nQuery: "`.
The prompt is part of the embedding cache key. Models are always loaded in float32,
because some checkpoints default to float16, which is several times slower on CPU.
`MAX_SEQ_LENGTH` optionally overrides the model token limit.

To encode on a Modal GPU instead of this machine, deploy the shared app first
(see [packages/modal-apps](../../packages/modal-apps/README.md)), then set
`EMBEDDING_BACKEND = "modal"`. Only the tokenizer is downloaded locally. Remote
embeddings get their own cache key (`backend: modal`).

Compare two runs (structure, and ARI/NMI against `demo_group` for the synthetic demo):

```bash
uv run python compare_runs.py output/<baseline-run> output/<candidate-run> --out output/comparisons/<name>
```

The original English Quick Start remains available with `uv run main.py`.
