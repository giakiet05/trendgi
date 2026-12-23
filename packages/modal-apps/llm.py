"""Self-hosted OpenAI-compatible LLM on Modal, for lab runs, tests and benchmarks only.

Production keeps using OpenAI. Create the secret `trend-llm-api` (key VLLM_API_KEY) once, then:
    uvx --from modal==1.6.4 modal run packages/modal-apps/llm.py::download
    uvx --from modal==1.6.4 modal deploy packages/modal-apps/llm.py
Stop the app after a lab session: any request to its URL starts a paid GPU container.
"""

import json
import subprocess
from pathlib import Path

import modal

APP_NAME = "trend-llm"
MODEL_ID = "Qwen/Qwen3.6-35B-A3B-FP8"
MODEL_REVISION = "c653bba46dfa06e9658dcc0b0dc87fe4685f14a2"
CACHE_DIR = "/cache"
PORT = 8000
MAX_MODEL_LEN = 32768

app = modal.App(APP_NAME)
image = (
    modal.Image.debian_slim(python_version="3.12")
    .uv_pip_install("vllm==0.35.0")
    .env({"HF_HOME": f"{CACHE_DIR}/huggingface", "PYTHONPATH": "/opt/guard"})
    .add_local_file(Path(__file__).with_name("llm_guard.py"), "/opt/guard/llm_guard.py")
)
# Separate from trend-hf-cache, which the production embedder reads.
weights = modal.Volume.from_name("trend-llm-cache", create_if_missing=True)


@app.function(image=image, volumes={CACHE_DIR: weights}, cpu=4, memory=8192, timeout=3600)
def download() -> None:
    """Download the pinned weights on a CPU container so no GPU time is spent waiting.

    Raises:
        OSError: If the model or revision cannot be downloaded.
    """
    from huggingface_hub import snapshot_download

    snapshot_download(MODEL_ID, revision=MODEL_REVISION)
    weights.commit()


@app.function(image=image, gpu="A100-80GB", volumes={CACHE_DIR: weights},
              secrets=[modal.Secret.from_name("trend-llm-api", required_keys=["VLLM_API_KEY"])],
              max_containers=1, scaledown_window=300, timeout=3600)
@modal.concurrent(max_inputs=64)
@modal.web_server(port=PORT, startup_timeout=1200)
def serve() -> None:
    """Start vLLM with thinking disabled; the key is read from VLLM_API_KEY."""
    subprocess.Popen([
        "vllm", "serve", MODEL_ID, "--revision", MODEL_REVISION, "--served-model-name", MODEL_ID,
        "--host", "0.0.0.0", "--port", str(PORT), "--max-model-len", str(MAX_MODEL_LEN),
        "--language-model-only", "--reasoning-parser", "qwen3", "--enable-prefix-caching",
        "--default-chat-template-kwargs", json.dumps({"enable_thinking": False}),
        "--middleware", "llm_guard.only_v1",
    ])
