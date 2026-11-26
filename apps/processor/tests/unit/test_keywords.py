"""Unit tests for c-TF-IDF keyword models: stop words, Vietnamese segmentation and display form."""

from __future__ import annotations

import unittest

import numpy as np
from trend_processor.processing.clustering import _readable_keywords, describe
from trend_processor.processing.keywords import (
    BREAK,
    analyze,
    analyze_tokens,
    display_term,
    encode_tokens,
    keyword_documents,
    keyword_models,
    keyword_tokens_version,
    load_stop_words,
    tokenize,
)
from trend_processor.worker.schemas import ProcessingParameters

SCORE = {"n_star": 10.0, "k_b": 2.0, "k_v": 2.0, "rho": 0.5, "w_b": 0.4, "w_v": 0.3, "w_s": 0.3}
LIFECYCLE = {"min_items_enough_data": 5, "min_channels_spread": 3, "change_ratio": 1.5, "stable_observations": 3,
             "falling_windows_to_end": 2}


def make_params() -> ProcessingParameters:
    """Return valid processing parameters for `describe` (only the seed matters there)."""

    return ProcessingParameters.model_validate({
        "max_item_age_hours": 720, "cluster_window_hours": 168, "trend_window_hours": 6, "baseline_windows": 4,
        "coverage_start": None, "min_cluster_size": 5, "min_samples": 2, "umap_neighbors": 5, "umap_components": 2,
        "seed": 42, "topic_match_threshold": 0.8, "score": SCORE, "lifecycle": LIFECYCLE,
    })


class StopWordTests(unittest.TestCase):
    """The packaged stop-word file loads in the tokenizer's token form."""

    def test_loads_packaged_file_in_token_form(self) -> None:
        """Comments and blank lines are skipped; multi-syllable entries are joined with `_`."""

        words = load_stop_words()
        self.assertTrue({"và", "của", "có_thể", "hôm_nay", "đăng_ký", "https", "fyp", "xuhuong", "video"} <= words)
        self.assertFalse(any(word.startswith("#") or " " in word or word != word.lower() for word in words))
        # Words that name a subject stay keywords.
        self.assertFalse({"việt_nam", "người", "giá", "hà_nội"} & words)


class TokenizeTests(unittest.TestCase):
    """The CountVectorizer tokenizer segments words and drops noise."""

    def test_segments_names_and_drops_stop_words(self) -> None:
        """Names become one token, stop words, URLs, numbers and emoji disappear."""

        tokens = tokenize("Hôm nay giá vàng tại Hà Nội tăng mạnh, xem https://vtv.vn/abc ngay 2026 🚀 #fyp")
        self.assertIn("hà_nội", tokens)
        self.assertTrue({"vàng", "giá_vàng"} & set(tokens))
        for noise in ("hôm_nay", "hôm", "tại", "ngay", "2026", "fyp", "https", "🚀", ","):
            self.assertNotIn(noise, tokens)
        self.assertTrue(all(token == token.lower() and " " not in token for token in tokens))
        self.assertFalse(any("/" in token or "." in token for token in tokens))

    def test_empty_text(self) -> None:
        """Empty or punctuation-only text yields no tokens."""

        self.assertEqual(tokenize(""), [])
        self.assertEqual(tokenize("... !!! 123"), [])

    def test_bigrams_only_join_adjacent_words(self) -> None:
        """Bigrams never span a dropped stop word, number or punctuation mark."""

        features = analyze("Đường lên đỉnh Olympia, chung kết năm 2026 dành cho người dưới 18 tuổi")
        self.assertIn("đỉnh olympia", features)
        for spanning in ("đường đỉnh", "olympia chung_kết", "người tuổi"):
            self.assertNotIn(spanning, features)
        unigrams = [feature for feature in features if " " not in feature]
        self.assertEqual(unigrams, tokenize("Đường lên đỉnh Olympia, chung kết năm 2026 dành cho người dưới 18 tuổi"))

    def test_display_term(self) -> None:
        """Joined syllables read as spaces again, also inside bigrams."""

        self.assertEqual(display_term("việt_nam giá_vàng"), "việt nam giá vàng")
        self.assertEqual(display_term("bão"), "bão")


class KeywordModelTests(unittest.TestCase):
    """Keyword models plug the tokenizer and frequent-word damping into BERTopic."""

    def test_models_configuration(self) -> None:
        """The vectorizer uses the analyzer and builds bigrams of segmented words; c-TF-IDF damps frequent words."""

        vectorizer, ctfidf = keyword_models()
        self.assertTrue(ctfidf.reduce_frequent_words)
        vectorizer.fit(["Giá vàng tại Hà Nội tăng mạnh", "Bão số năm đổ bộ vào Hà Nội"])
        self.assertIs(vectorizer.analyzer, analyze)
        features = set(vectorizer.get_feature_names_out())
        self.assertIn("hà_nội", features)
        self.assertTrue(any(" " in feature for feature in features))
        self.assertFalse({"tại", "vào"} & features)

    def test_readable_keywords_drop_repeats(self) -> None:
        """A segmented word and the bigram of its syllables become one keyword with the better weight."""

        topic = [("iphone_duo", 0.9), ("apple", 0.5), ("iphone duo", 0.4), ("", 0.1)]
        self.assertEqual(_readable_keywords(topic), [("iphone duo", 0.9), ("apple", 0.5)])

    def test_describe_stores_readable_keywords(self) -> None:
        """`describe` keeps the given partition and returns keywords with spaces instead of `_`."""

        texts = [f"Người dân Hà Nội chuẩn bị đón bão số năm, tin {i}" for i in range(6)]
        texts += [f"Giá vàng trong nước hôm nay tăng mạnh theo thế giới, tin {i}" for i in range(6)]
        labels = np.asarray([0] * 6 + [1] * 6)
        embeddings = np.eye(12, dtype=np.float32)
        result = describe(texts, embeddings, labels, make_params())
        self.assertEqual(sorted(sorted(c.members) for c in result.clusters), [list(range(6)), list(range(6, 12))])
        terms = [term for cluster in result.clusters for term, _ in cluster.keywords]
        self.assertTrue(terms)
        self.assertFalse(any("_" in term for term in terms))
        self.assertIn("hà nội", terms)
        self.assertFalse({"hôm nay", "trong", "theo"} & set(terms))



class StoredTokenTests(unittest.TestCase):
    """Tokens segmented once at BUILD_DOCUMENTS give the same features as segmenting at clustering (plan v0.7 3.12)."""

    TEXTS = [
        "Chủ tịch Quốc hội Lào thăm chính thức Việt Nam từ ngày 3/11, gặp Tổng Bí thư.",
        "Đường lên đỉnh Olympia 2026: Anh Đức vô địch!!! #olympia https://vtv.vn/x",
        "Công nhân nhà máy ECCO lo lắng về lương thưởng Tết, u-23 Việt Nam thắng 2-0.",
        "",
        "và của là thì 123 ...",
    ]

    def test_encoded_tokens_give_the_same_features_as_raw_text(self) -> None:
        """For every text, features of the stored form equal `analyze` of the text."""

        for text in self.TEXTS:
            encoded = encode_tokens(text)
            self.assertEqual(analyze_tokens(encoded), analyze(text), text)
            self.assertTrue(encoded.startswith(BREAK) and encoded.endswith(BREAK), encoded)
            self.assertNotIn(f"{BREAK} {BREAK}", encoded)

    def test_joined_documents_never_form_a_bigram_across_them(self) -> None:
        """BERTopic joins a cluster's documents with spaces; the boundary breaks bigrams."""

        first, second = encode_tokens("giá vàng tăng"), encode_tokens("bão đổ bộ")
        self.assertEqual(sorted(analyze_tokens(f"{first} {second}")), sorted(analyze_tokens(first) + analyze_tokens(second)))

    def test_keyword_documents_segment_only_missing_tokens(self) -> None:
        """Stored tokens are used as they are; None is segmented; lengths must match."""

        texts = ["giá vàng tăng", "bão đổ bộ"]
        self.assertEqual(keyword_documents(texts, ["| sẵn_có |", None]), ["| sẵn_có |", encode_tokens("bão đổ bộ")])
        self.assertEqual(keyword_documents(texts), [encode_tokens(text) for text in texts])
        with self.assertRaises(ValueError):
            keyword_documents(texts, [None])

    def test_version_is_stable(self) -> None:
        """The version is a 16-character hex digest, the same on every call."""

        version = keyword_tokens_version()
        self.assertRegex(version, r"^[0-9a-f]{16}$")
        self.assertEqual(version, keyword_tokens_version())

    def test_describe_with_stored_tokens_matches_raw_texts(self) -> None:
        """Clustering keywords are the same whether tokens were stored or segmented on the spot."""

        texts = [f"Người dân Hà Nội chuẩn bị đón bão số năm, tin {i}" for i in range(6)]
        texts += [f"Giá vàng trong nước hôm nay tăng mạnh theo thế giới, tin {i}" for i in range(6)]
        labels = np.asarray([0] * 6 + [1] * 6)
        embeddings = np.eye(12, dtype=np.float32)
        raw = describe(texts, embeddings, labels, make_params())
        tokens = [encode_tokens(text) if i % 2 else None for i, text in enumerate(texts)]
        stored = describe(texts, embeddings, labels, make_params(), tokens)
        self.assertEqual([cluster.keywords for cluster in stored.clusters], [cluster.keywords for cluster in raw.clusters])


if __name__ == "__main__":
    unittest.main()
