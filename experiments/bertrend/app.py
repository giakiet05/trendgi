"""Launch the upstream Weak Signals demo with local Vietnamese experiment defaults."""

from pathlib import Path

import streamlit as st

from bertrend.config.parameters import ENGLISH_EMBEDDING_MODELS

MODEL_ID = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
if MODEL_ID not in ENGLISH_EMBEDDING_MODELS:
    ENGLISH_EMBEDDING_MODELS.insert(0, MODEL_ID)

for key, value in {
    "embedding_service_type": "local",
    "language": "English",
    "embedding_model_name": MODEL_ID,
    "embedding_dtype": "float32",
    "internationalization_language": "en",
    "selected_files": [Path("synthetic-smoke.jsonl")],
}.items():
    st.session_state.setdefault(key, value)

from bertrend.demos.weak_signals.app import main

main()
