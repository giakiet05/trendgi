# Modal apps

Shared GPU apps deployed to [Modal](https://modal.com). They belong to no single service:
The Processor and research experiments use the configured embedding/OCR apps.
These are deploy scripts, not an importable package. Callers look apps up by name.

## `embed.py`: app `trend-embed`

Sentence-transformers encoder on a GPU, loaded in float32. Modal tries L4 first, then A10, then T4,
because L4 capacity is sometimes unavailable. `describe()["device"]` reports what ran. Model weights are cached
in the Modal Volume `trend-hf-cache`, and containers scale to zero after 120 s idle.

### Deploy

Log in once with `modal setup`. Then deploy from the repository root:

```bash
uvx --from modal==1.6.4 modal deploy packages/modal-apps/embed.py
```

Redeploy after editing `embed.py`. The image pins `torch`, `sentence-transformers` and
`transformers` to the versions used locally by `experiments/bertopic`.

### Call contract

```python
import modal

Embedder = modal.Cls.from_name("trend-embed", "Embedder")
embedder = Embedder(model_id="intfloat/multilingual-e5-large-instruct", revision="", max_seq_length=0)
info = embedder.describe.remote()
npy_bytes = embedder.encode.remote(docs, prompt, normalize, batch_size)
```

Parameters:

- `model_id`: the Hugging Face model ID.
- `revision`: pass a commit hash, resolved on the caller side with
  `huggingface_hub.HfApi().model_info(model_id).sha`. The container echoes it back in `describe()`.
  An empty string loads the default branch, but the container may then fail to report the commit.
- `max_seq_length`: `0` keeps the model's default limit.

Each distinct set of parameters gets its own loaded model.

Methods:

- `describe()` returns a dict with `resolved_revision`, `max_sequence_length`, `dimension`,
  `sentence_transformers`, `transformers`, `torch` and `device`.
- `encode(docs: list[str], prompt: str, normalize: bool, batch_size: int)` returns `numpy.save`
  bytes for a float32 matrix of shape `(len(docs), dimension)`. Use `""` for no prompt.
  Callers chunk large inputs themselves; the experiment uses 1,024 documents per call.

Only primitive types and `.npy` bytes cross the boundary, so the caller's Python version
does not have to match the container's (3.12).

## `ocr.py`: app `trend-ocr`

Reads text in images with the OCR baseline chosen on 05/11/2026 (see `docs/research/ocr-research-notes.md`):
PaddleOCR `PP-OCRv6_tiny_det` finds text regions on the CPU, then VietOCR `vgg_seq2seq` reads each
rectified region on a GPU (L4, then A10, then T4). Pinned model files are downloaded once into the Modal
Volume `trend-ocr-models` and checked against their SHA-256. Containers scale to zero after 120 s idle.

```bash
uvx --from modal==1.6.4 modal deploy packages/modal-apps/ocr.py
```

### Call contract

```python
import modal

ocr = modal.Cls.from_name("trend-ocr", "Ocr")()
info = ocr.describe.remote()          # model revisions, checksums, versions, options, device
results = ocr.extract.remote([image_bytes, ...])
```

Each result is `{"status": "success" | "no_text_detected" | "error", "text", "regions": [{"text", "score",
"polygon"}], "skipped_regions", "seconds"}`; `text` joins region texts with newlines in Paddle's region order.
The processor (`EXTRACT_OCR`) refuses an app whose `describe()` does not match `OCR_MODEL`.

On the frozen 30-image sample of 05/11 the GPU app matches the CPU run: 24 images with text, 6 without, text
differing from the CPU output by 0.02% of characters, and the same 6.63% CER on the 14 labeled lines
(`experiments/ocr/modal_compare.py`).

## `llm.py`: apps `trend-llm-gemma` and `trend-llm`

OpenAI-compatible vLLM server on one A100 80 GB, with thinking disabled. `TREND_LLM=gemma` (default) serves
`RedHatAI/gemma-4-31B-it-FP8-dynamic` as `trend-llm-gemma`; `TREND_LLM=qwen` serves `Qwen/Qwen3.6-35B-A3B-FP8` as
`trend-llm`. Lab runs use Gemma: it judged topics better in the comparison of 2026-12-24.
For lab runs, tests and benchmarks only; production uses OpenAI.

The API key lives in the Modal secret `trend-llm-api` (`VLLM_API_KEY`). `llm_guard.py` blocks every route
except `/health` and `/v1/*`. Download the weights once on a CPU container, then deploy:

```bash
uvx --from modal==1.6.4 modal run packages/modal-apps/llm.py::download
uvx --from modal==1.6.4 modal deploy packages/modal-apps/llm.py
```

The first request waits about 6 minutes for the GPU and model. The container stops after 300 s idle, but any
request to the public URL starts it again, so stop the app after each session:

```bash
uvx --from modal==1.6.4 modal app stop trend-llm-gemma --yes
```

Speed and quality against `gpt-6-luna`: [report](../../experiments/self-hosted-llm/REPORT.md).
