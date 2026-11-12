# Modal apps

Shared GPU apps deployed to [Modal](https://modal.com). They belong to no single service:
`experiments/bertopic` uses them now, and the processor is expected to later.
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
