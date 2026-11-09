"""Exercise the real Streamlit demo and the complete temporal modeling pipeline."""

import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import numpy as np
from streamlit.testing.v1 import AppTest


def test_demo_defaults_and_data_loading() -> None:
    """Render the app, load the fixture, and reject Streamlit exceptions or wrong defaults."""
    with patch(
        "bertrend.demos.weak_signals.app.display_embed_documents_component"
    ) as component:
        app = AppTest.from_file("/opt/bertrend/app.py", default_timeout=120).run()
    component.assert_called_once_with(include_token_embeddings=False)
    assert not app.exception, app.exception
    assert app.session_state["embedding_service_type"] == "local"
    assert app.session_state["language"] == "English"
    assert "multilingual-MiniLM" in app.session_state["embedding_model_name"]
    assert app.session_state["selected_files"] == [Path("synthetic-smoke.jsonl")]
    assert len(app.session_state["time_filtered_df"]) == 72
    assert app.session_state["split_by_paragraph"] == "no"
    assert app.session_state["granularity"] == 1


def test_demo_embedding_uses_sentence_only_cache() -> None:
    """Click the real embedding action and verify the Weak Signals UI receives no token arrays."""
    # Isolate the actual component because AppTest cannot serialize the demo's
    # translated segmented-control widget when simulating a second page run.
    app = AppTest.from_string('''
from pathlib import Path
import streamlit as st
from bertrend.utils.data_loading import load_data
from bertrend.demos.demos_utils.embed_documents_component import display_embed_documents_component
st.session_state.setdefault("internationalization_language", "en")
st.session_state.setdefault("embedding_service_type", "local")
st.session_state.setdefault("embedding_model_name", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
st.session_state.setdefault("embedding_dtype", "float32")
st.session_state.setdefault("time_filtered_df", load_data(Path("/opt/bertrend/fixtures/smoke.jsonl"), language="English"))
display_embed_documents_component(include_token_embeddings=False)
''', default_timeout=180).run()
    button = next(button for button in app.button if button.label == "Embed Documents")
    button.click().run()
    assert not app.exception, app.exception
    assert app.session_state["data_embedded"] is True
    assert app.session_state["embeddings"].shape == (72, 384)
    assert app.session_state["token_strings"] is None
    assert app.session_state["token_embeddings"] is None


def test_temporal_pipeline(tmp_path: Path) -> None:
    """Embed real Vietnamese text and verify all three periods train, merge, save, and classify."""
    from bertrend.BERTopicModel import BERTopicModel
    from bertrend.BERTrend import BERTrend
    from bertrend.services.embedding_service import EmbeddingService
    from bertrend.utils.data_loading import group_by_days, load_data

    frame = load_data(Path("/opt/bertrend/fixtures/smoke.jsonl"), language="English")
    encoder = EmbeddingService(
        local=True,
        model_name="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        embedding_dtype="float32",
    )
    embeddings, strings, tokens = encoder.embed(
        frame["text"], include_token_embeddings=False, cache_dir=tmp_path
    )
    assert strings is None and tokens is None
    assert embeddings.shape == (72, 384)
    assert np.isfinite(embeddings).all()
    # The optimized path must preserve the vectors produced by the original path.
    original, original_strings, original_tokens = encoder.embed(frame["text"].iloc[:16])
    assert original_strings is not None and original_tokens is not None
    np.testing.assert_allclose(embeddings[:16], original, rtol=1e-5, atol=1e-6)
    model = BERTrend(
        config_file="""
granularity = 1
min_similarity = 0.7
decay_factor = 0.01
decay_power = 2
signal_classif_lower_bound = 10
signal_classif_upper_bound = 75
""",
        topic_model=BERTopicModel(),
    )
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = Path("/workspace/output") / f"smoke-{stamp}"
    periods = group_by_days(frame, day_granularity=1)
    model.train_topic_models(periods, encoder.embedding_model, embeddings, output)
    restored = model.restore_topic_models(models_path=output)
    assert len(restored) == 3, "Upstream may report fitted despite failed periods"
    assert all(
        (topic_model.get_topic_info()["Topic"] >= 0).any()
        for topic_model in restored.values()
    )
    keywords = [
        keyword
        for topic_model in restored.values()
        for representation in topic_model.get_topic_info()["Representation"]
        for keyword in representation
    ]
    assert any("việt" in keyword for keyword in keywords), "Vietnamese accents were stripped"
    assert model.all_merge_histories_df is not None
    assert not model.all_merge_histories_df.empty
    model.calculate_signal_popularity()
    assert model.topic_sizes
    noise, weak, strong = model.classify_signals(7, max(periods))
    assert len(noise) + len(weak) + len(strong) > 0
    model.save_model(models_path=output)
    summary = {
        "documents": len(frame),
        "embedding_shape": list(embeddings.shape),
        "periods_trained": len(restored),
        "merge_records": len(model.all_merge_histories_df),
        "tracked_topics": len(model.topic_sizes),
        "signals": {"noise": len(noise), "weak": len(weak), "strong": len(strong)},
        "scope": "Synthetic technical smoke test; not trend quality evaluation",
    }
    (output / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary))
