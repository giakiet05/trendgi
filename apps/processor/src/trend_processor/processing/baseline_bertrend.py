"""BERTrend-style noise / weak / strong signal labels, kept only as an evaluation baseline.

Re-implements the idea of BERTrend (rte-france/BERTrend, trend_analysis/weak_signals.py) on our
window counts: popularity accumulates document counts and decays exponentially while a topic is idle;
labels compare the latest popularity with the 10th/75th percentiles of all popularity values.
It is stored next to the thesis status but never drives the lifecycle.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

import numpy as np

# BERTrend defaults (bertrend_default_config.toml): decay_factor 0.01, decay_power 2, bounds 10 / 75.
DECAY_FACTOR = 0.01
DECAY_POWER = 2
LOWER_PERCENTILE = 10
UPPER_PERCENTILE = 75
# BERTrend checks the slope over the last 14 days with daily slices; we use the last 14 windows.
SLOPE_WINDOWS = 14


def popularity_series(counts_oldest_first: Sequence[int]) -> list[float]:
    """Accumulate popularity per window with exponential decay while idle.

    Args:
        counts_oldest_first: Document count per window, oldest first.

    Returns:
        Popularity per window.
    """

    series: list[float] = []
    last_value, last_update = 0.0, None
    for index, count in enumerate(counts_oldest_first):
        if count > 0:
            last_value = (series[-1] if series else 0.0) + count
            last_update = index
            series.append(last_value)
        elif last_update is None:
            series.append(0.0)
        else:
            series.append(last_value * math.exp(-DECAY_FACTOR * (index - last_update) ** DECAY_POWER))
    return series


def classify_signals(counts: Mapping[str, Sequence[int]]) -> dict[str, dict]:
    """Label every topic as noise, weak or strong at the newest window.

    Args:
        counts: Window counts per topic ID, oldest first; all sequences have the same length.

    Returns:
        `{topic_id: {"popularity": float, "signal": "noise"|"weak"|"strong"}}`; empty input gives an empty result.
    """

    series = {topic_id: popularity_series(values) for topic_id, values in counts.items()}
    positive = [value for values in series.values() for value in values if value > 1e-5]
    if not positive:
        return {topic_id: {"popularity": 0.0, "signal": "noise"} for topic_id in series}
    lower, upper = np.percentile(positive, LOWER_PERCENTILE), np.percentile(positive, UPPER_PERCENTILE)
    result = {}
    for topic_id, values in series.items():
        latest = values[-1] if values else 0.0
        if latest > upper:
            signal = "strong"
        elif latest >= lower and _rising(values[-SLOPE_WINDOWS:]):
            signal = "weak"
        else:
            signal = "noise"
        result[topic_id] = {"popularity": round(float(latest), 6), "signal": signal}
    return result


def _rising(values: Sequence[float]) -> bool:
    """Return True when the least-squares slope of the values is positive."""

    if len(values) < 2:
        return False
    return float(np.polyfit(np.arange(len(values)), np.asarray(values, dtype=float), 1)[0]) > 0
