"""Remove the direction every document of a window shares (used by FILTER_OFF_QUERY and CLUSTER_DOCUMENTS).

Each step centers on the mean of its own documents: the gate looks at every selected document, clustering only at the
ones it kept.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np

# Rows handled at once where a whole-matrix expression would hold several temporary copies of it.
CHUNK_ROWS = 4096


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


def mean_of_chunks(chunks: Iterable[np.ndarray]) -> np.ndarray:
    """Average the rows of a matrix that arrives in pieces.

    Rows are added in order, which is what `matrix.mean(axis=0)` does, so the result is the same to the last bit.

    Args:
        chunks: Matrices `(m, d)` of one dtype, in row order.

    Returns:
        Mean row `(d,)` in the dtype of the chunks.

    Raises:
        ValueError: There is no row to average.
    """

    total, count = None, 0
    for chunk in chunks:
        if len(chunk):
            total = np.add.reduce(chunk if total is None else np.concatenate([total[None], chunk]), axis=0)
            count += len(chunk)
    if total is None:
        raise ValueError("cannot average zero rows")
    return np.true_divide(total, np.intp(count), out=total, casting="unsafe")


def centered_unit_rows(matrix: np.ndarray, *, in_place: bool = False) -> np.ndarray:
    """Return `center(unit_rows(matrix))[0]` while holding only the result next to the input.

    The plain expression keeps up to three extra copies of the window, which is what filled the worker's memory.

    Args:
        matrix: Matrix `(n, d)` with at least one row.
        in_place: Overwrite `matrix` with the result instead of allocating a second matrix.

    Returns:
        Centered unit vectors, equal to the plain expression to the last bit.
    """

    starts = range(0, len(matrix), CHUNK_ROWS)
    mean = mean_of_chunks(unit_rows(matrix[start:start + CHUNK_ROWS]) for start in starts)
    result = matrix if in_place else np.empty_like(matrix)
    for start in starts:
        result[start:start + CHUNK_ROWS] = center(unit_rows(matrix[start:start + CHUNK_ROWS]), mean)[0]
    return result
