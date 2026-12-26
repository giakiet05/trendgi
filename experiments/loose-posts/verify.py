"""Check that the simulation of the current rules gives back exactly what the pipeline stored."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from simulate import Replay

COUNTS = ("posts_24h", "previous_posts_24h", "channels_24h", "sources_24h")
STATE = ("trend_id", "trend_status", "low_streak")


def compare_with_stored(replay: Replay, runs: Sequence[Mapping], trends: Sequence[Mapping]) -> dict:
    """Compare a replay with the stored observations and trends.

    Args:
        replay: Replay of the current rules.
        runs: Exported runs.
        trends: Stored trends of the series.

    Returns:
        Rows compared, share equal on counts and on trend state, trends equal in opening, end and reason, and the
        first differences.
    """

    position = {run["run_id"]: index for index, run in enumerate(runs)}
    rows = same_counts = same_state = missing = 0
    differences = []
    for index, run in enumerate(runs):
        stored = {row["topic_id"]: row for row in run["observations"]}
        missing += len(stored.keys() ^ replay.rows[index].keys())
        for topic_id in stored.keys() & replay.rows[index].keys():
            expected, found = stored[topic_id], replay.rows[index][topic_id]
            counts = all(expected[key] == found[key] for key in COUNTS)
            state = all(expected[key] == found[key] for key in STATE)
            rows, same_counts, same_state = rows + 1, same_counts + counts, same_state + state
            if not (counts and state):
                differences.append({"run": index, "topic_id": topic_id, "stored": {key: expected[key] for key in (*COUNTS, *STATE)}, "found": found})
    found = {trend.id: trend for trend in replay.trends}
    equal = 0
    for trend in trends:
        own = found.get(trend["_id"])
        wanted = (position[trend["created_by_run_id"]], position.get(trend["ended_run_id"]), trend["end_reason"], trend["topic_id"], trend["status"],
                  trend["peak_posts"])
        same = own is not None and wanted == (own.opened, own.ended, own.reason, own.topic_id, own.state.status, own.state.peak_posts)
        equal += same
        if not same:
            differences.append({"trend_id": trend["_id"], "stored": wanted, "found": own and (own.opened, own.ended, own.reason, own.topic_id,
                                                                                               own.state.status, own.state.peak_posts)})
    return {"rows": rows, "rows_missing": missing, "same_counts": round(same_counts / rows, 4), "same_state": round(same_state / rows, 4),
            "trends_stored": len(trends), "trends_simulated": len(replay.trends), "trends_equal": equal, "differences": differences[:20]}
