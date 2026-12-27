"""Tell Vietnamese clusters from foreign ones without a language model."""

from __future__ import annotations

import re
from collections.abc import Sequence

# Characters distinctive to Vietnamese (excluding accents shared with French/Spanish like é, è, ê, à, ô).
_VI_DISTINCTIVE_RE = re.compile(
    r"[ăâđơưĂÂĐƠƯảãạẳẵặẩẫậẻẽẹểễệỉĩịỏõọổỗộởỡợủũụửữựỷỹỵẢÃẠẲẴẶẨẪẬẺẼẸỂỄỆỈĨỊỎÕỌỔỖỘỞỠỢỦŨỤỬỮỰỶỸỴ]"
)
# Fewer texts than this are too little evidence to call a cluster foreign.
MIN_SAMPLE = 5


def vietnamese_share(texts: Sequence[str]) -> float:
    """Return the share of non-empty texts with Vietnamese-distinctive characters; 1.0 without any text."""

    filled = [text for text in texts if text and text.strip()]
    return sum(1 for text in filled if _VI_DISTINCTIVE_RE.search(text)) / len(filled) if filled else 1.0


def is_foreign(texts: Sequence[str], min_share: float) -> bool:
    """Tell whether a cluster is predominantly not Vietnamese.

    Args:
        texts: Sampled texts of the cluster.
        min_share: Smallest share of texts with Vietnamese characters a Vietnamese cluster has.

    Returns:
        True for a foreign cluster; False when there are fewer than `MIN_SAMPLE` texts.
    """

    return sum(1 for text in texts if text and text.strip()) >= MIN_SAMPLE and vietnamese_share(texts) < min_share
