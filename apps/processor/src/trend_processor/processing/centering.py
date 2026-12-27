"""Remove the direction every document of a window shares (used by FILTER_OFF_QUERY and CLUSTER_DOCUMENTS).

Each step centers on the mean of its own documents: the gate looks at every selected document, clustering only at the
ones it kept.
"""

from __future__ import annotations

import numpy as np


def unit_rows(matrix: np.ndarray) -> np.ndarray:
    """Return the rows L2-normalized; zero rows stay zero.

    Args:
        matrix: Matrix `(n, d)`.

    Returns:
        Matrix of the same shape and dtype.
    """

    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return np.divide(matrix, norms, out=np.zeros_like(matrix), where=norms > 0)


def center(vectors: np.ndarray, mean: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Subtract a mean from unit vectors and normalize the result again.

    Args:
        vectors: Matrix `(n, d)`, L2-normalized.
        mean: Mean to subtract; None uses the mean of `vectors`.

    Returns:
        The centered unit vectors and the mean used, so other vectors can be moved to the same space.
    """

    used = vectors.mean(axis=0) if mean is None else mean
    return unit_rows(vectors - used), used
