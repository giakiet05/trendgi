"""Keyword models of c-TF-IDF: Vietnamese word segmentation, stop words and frequent-word damping.

Keywords only name topics and feed the LLM step; nothing here changes clusters. Multi-syllable words
are joined with `_` while counting (`việt_nam`) and turned back into spaces for storage and display.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Callable
from functools import cache
from importlib import metadata, resources
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from bertopic.vectorizers import ClassTfidfTransformer
    from sklearn.feature_extraction.text import CountVectorizer

STOP_WORDS_RESOURCE = "resources/stopwords_vi.txt"
# Joins the syllables of one segmented word so CountVectorizer sees it as a single token.
WORD_JOINER = "_"
# A keyword token is word characters (syllables joined by `_`, `-` inside codes like "u-23") with at least one
# letter: punctuation, emoji, URLs and bare numbers carry no topic name.
_TOKEN = re.compile(r"[\w-]+", re.UNICODE)
_LETTER = re.compile(r"[^\W\d_]", re.UNICODE)
# Marks a dropped word (stop word, number, punctuation) in stored tokens; a bigram never spans it. Kept tokens
# match `_TOKEN`, so they never contain it, and it also separates documents joined by BERTopic.
BREAK = "|"
# Bump when the stored token format or `_segments` changes; with the segmenter version and the stop words it
# forms `keyword_tokens_version`.
SEGMENT_FORMAT = "segments-v1"


@cache
def load_stop_words() -> frozenset[str]:
    """Load the packaged Vietnamese stop words in segmented token form.

    Returns:
        Lowercased NFC stop words with syllables joined by `_` (`có thể` becomes `có_thể`).

    Raises:
        FileNotFoundError: The resource file is missing from the installed package.
    """

    text = resources.files("trend_processor.processing").joinpath(STOP_WORDS_RESOURCE).read_text(encoding="utf-8")
    words = set()
    for line in text.splitlines():
        entry = line.strip()
        if entry and not entry.startswith("#"):
            words.add(_token_form(entry))
    return frozenset(words)


def tokenize(text: str) -> list[str]:
    """Split a text into keyword tokens: segmented words, lowercased, without stop words.

    Args:
        text: One analysis text.

    Returns:
        Tokens in text order, multi-syllable words joined by `_`.
    """

    return [token for token in _segments(text) if token is not None]


def analyze(text: str) -> list[str]:
    """Return the keyword features of one text: segmented words and bigrams of adjacent words.

    Used as the `CountVectorizer` analyzer. Unlike CountVectorizer's own stop words, a bigram never
    spans a dropped stop word, number or punctuation mark, so "đường lên đỉnh" yields no "đường đỉnh".

    Args:
        text: One analysis text.

    Returns:
        Unigrams in text order followed by space-separated bigrams.
    """

    segments = _segments(text)
    unigrams = [token for token in segments if token is not None]
    # Pairs each segment with its successor, so the shorter second list is intended.
    pairs = zip(segments, segments[1:], strict=False)
    bigrams = [f"{left} {right}" for left, right in pairs if left is not None and right is not None]
    return unigrams + bigrams


@cache
def keyword_tokens_version() -> str:
    """Return the version of stored keyword tokens: segmenter release, stop words and token format.

    Tokens stored with another version are segmented again, so a new underthesea or stop word list never
    mixes with old tokens.

    Returns:
        A 16-character hex digest.

    Raises:
        FileNotFoundError: The stop words resource is missing.
    """

    try:
        segmenter = metadata.version("underthesea")
    except metadata.PackageNotFoundError:
        segmenter = "missing"
    stop_words = resources.files("trend_processor.processing").joinpath(STOP_WORDS_RESOURCE).read_text(encoding="utf-8")
    return hashlib.sha256(f"{SEGMENT_FORMAT}|{segmenter}|{stop_words}".encode()).hexdigest()[:16]


def encode_tokens(text: str) -> str:
    """Segment a text once into the stored keyword token form (plan v0.7 section 3.12).

    Kept tokens are separated by spaces, every run of dropped words becomes one `BREAK`, and the result
    starts and ends with `BREAK` so documents joined with a space never form a bigram across them.

    Args:
        text: One analysis text.

    Returns:
        Encoded tokens, e.g. `| chủ_tịch quốc_hội lào | việt_nam |`.
    """

    parts = [BREAK]
    for token in _segments(text):
        if token is not None:
            parts.append(token)
        elif parts[-1] != BREAK:
            parts.append(BREAK)
    if parts[-1] != BREAK:
        parts.append(BREAK)
    return " ".join(parts)


def analyze_tokens(encoded: str) -> list[str]:
    """Return the keyword features of encoded tokens, as `analyze` does for raw text.

    Used as the `CountVectorizer` analyzer over stored tokens; also accepts several encoded documents
    joined with spaces, which is how BERTopic hands a cluster to the vectorizer.

    Args:
        encoded: Output of `encode_tokens`, alone or several joined.

    Returns:
        Unigrams in order followed by space-separated bigrams that do not span a `BREAK`.
    """

    segments: list[str | None] = [None if part == BREAK else part for part in encoded.split()]
    unigrams = [token for token in segments if token is not None]
    # Pairs each segment with its successor, so the shorter second list is intended.
    pairs = zip(segments, segments[1:], strict=False)
    return unigrams + [f"{left} {right}" for left, right in pairs if left is not None and right is not None]


def keyword_documents(texts: list[str] | tuple[str, ...], tokens: list[str | None] | tuple[str | None, ...] | None = None) -> list[str]:
    """Return encoded tokens per document, segmenting only those without stored tokens.

    Args:
        texts: Analysis texts.
        tokens: Stored tokens of the current `keyword_tokens_version` per text, None where missing; None
            for none at all.

    Returns:
        Encoded tokens in the same order as `texts`.

    Raises:
        ValueError: `tokens` and `texts` differ in length.
    """

    if tokens is None:
        return [encode_tokens(text) for text in texts]
    if len(tokens) != len(texts):
        raise ValueError("tokens and texts must have the same length")
    return [stored if stored is not None else encode_tokens(text) for text, stored in zip(texts, tokens, strict=True)]


def display_term(term: str) -> str:
    """Turn a counted token or n-gram back into readable text (`việt_nam giá_vàng` -> `việt nam giá vàng`).

    Args:
        term: Feature name of the keyword vectorizer.

    Returns:
        The term with `_` replaced by spaces.
    """

    return term.replace(WORD_JOINER, " ")


def keyword_models(analyzer: Callable[[str], list[str]] = analyze) -> tuple[CountVectorizer, ClassTfidfTransformer]:
    """Build the vectorizer and c-TF-IDF models used for cluster keywords.

    Args:
        analyzer: Feature extractor of one (joined) document: `analyze` for raw text, `analyze_tokens`
            for encoded tokens.

    Returns:
        A `CountVectorizer` over `analyzer` (unigrams and bigrams of segmented words) and a
        `ClassTfidfTransformer` that dampens words frequent in every cluster (`reduce_frequent_words`).
    """

    from bertopic.vectorizers import ClassTfidfTransformer
    from sklearn.feature_extraction.text import CountVectorizer

    return CountVectorizer(analyzer=analyzer, min_df=1), ClassTfidfTransformer(reduce_frequent_words=True)


def _segments(text: str) -> list[str | None]:
    """Segment a text into words in token form; None marks a dropped word (stop word, number, punctuation).

    Segmentation runs on the original casing because capitals help the segmenter find names
    (`Hà Nội`, `Việt Nam`); tokens are lowercased afterwards.
    """

    from underthesea import word_tokenize

    stop_words = load_stop_words()
    segments: list[str | None] = []
    for word in word_tokenize(unicodedata.normalize("NFC", text)):
        token = _token_form(word)
        keep = len(token) > 1 and _TOKEN.fullmatch(token) and _LETTER.search(token) and token not in stop_words
        segments.append(token if keep else None)
    return segments


def _token_form(word: str) -> str:
    """Return the counted form of one word: NFC, lowercased, inner whitespace replaced by `_`."""

    return WORD_JOINER.join(unicodedata.normalize("NFC", word).lower().split())
