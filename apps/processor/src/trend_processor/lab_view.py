"""Render a finished lab series into one static HTML page for reading its topics and trends.

A lab series lives in the shared `lab` database next to every other experiment, and the dashboard reads a
whole database without a namespace filter, so it cannot show one series. This module reads only what the
series' runs wrote (topic observations, topics, trends, trend observations) and writes a self-contained page
that opens from disk: no server, no network, nothing written to MongoDB.
"""

from __future__ import annotations

import html
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from pymongo.database import Database

RUNS = "pipeline_runs"
TOPICS = "topics"
TOPIC_OBSERVATIONS = "topic_observations"
TRENDS = "trends"
TREND_OBSERVATIONS = "trend_observations"
DISPLAY_ZONE = timezone(timedelta(hours=7))
SCOPES = ("EVENT", "GENERAL", "NOISE")
SCOPE_LABELS = {"EVENT": "Sự kiện", "GENERAL": "Chủ đề chung", "NOISE": "Nhiễu", None: "Chưa phân tích"}
STATUS_LABELS = {"CANDIDATE": "Mới nổi", "RISING": "Đang lên", "STABLE": "Ổn định", "PEAKED": "Ổn định", "FALLING": "Hạ nhiệt",
                 "ENDED": "Kết thúc", "DISMISSED": "Bỏ qua"}


@dataclass(frozen=True)
class TopicView:
    """One topic of the series with its activity per run.

    Attributes:
        topic_id: Topic ID.
        name: LLM name, or the keyword name when the topic was not analyzed.
        summary: LLM summary, if any.
        scope: LLM scope (EVENT, GENERAL, NOISE) or None.
        keywords: Top keywords.
        items: Items of the topic in each run's trend window, aligned with `SeriesView.run_times`;
            None where the topic was not observed.
    """

    topic_id: str
    name: str
    summary: str | None
    scope: str | None
    keywords: tuple[str, ...]
    items: tuple[int | None, ...]

    @property
    def runs_seen(self) -> int:
        """Return the number of runs in which the topic was observed."""

        return sum(value is not None for value in self.items)

    @property
    def peak(self) -> int:
        """Return the largest item count of the topic in one run window."""

        return max((value for value in self.items if value is not None), default=0)


@dataclass(frozen=True)
class TrendView:
    """One trend of the series with its status per run.

    Attributes:
        trend_id: Trend ID.
        topic_id: Topic the trend belongs to.
        status: Current status.
        statuses: Status in each run, aligned with `SeriesView.run_times`; None where not observed.
        peak_items: Largest item count observed.
        peak_z: Largest detection z-score observed, if any.
        wave: Wave number of a lifecycle v2 trend (1 for v1 trends).
    """

    trend_id: str
    topic_id: str
    status: str
    statuses: tuple[str | None, ...]
    peak_items: int
    peak_z: float | None
    wave: int = 1

    @property
    def first_index(self) -> int:
        """Return the index of the first run in which the trend was observed."""

        return next((index for index, status in enumerate(self.statuses) if status), len(self.statuses))


@dataclass(frozen=True)
class SeriesView:
    """Everything the page shows for one series.

    Attributes:
        name: Series name.
        run_times: Evaluation time of each run, ascending.
        topics: Topics observed in the series.
        trends: Trends created by the series' runs.
    """

    name: str
    run_times: tuple[datetime, ...]
    topics: tuple[TopicView, ...]
    trends: tuple[TrendView, ...]


def load_view(db: Database, name: str, run_ids: Iterable[str], trend_namespace: str | None = None) -> SeriesView:
    """Read the topics and trends a lab series wrote.

    Args:
        db: Lab database.
        name: Series name shown on the page.
        run_ids: Runs of the series.
        trend_namespace: Namespace of the trend evaluation to show (`lab evaluate --set topic_namespace=...`);
            None shows trends without one.

    Returns:
        The series view; topics of other topic namespaces and trends of other runs are left out.

    Raises:
        ValueError: If none of the runs exists.
    """

    ids = list(dict.fromkeys(run_ids))
    runs = sorted(db[RUNS].find({"_id": {"$in": ids}}, {"evaluated_at": 1, "parameters.topic_namespace": 1}),
                  key=lambda run: run["evaluated_at"])
    if not runs:
        raise ValueError("none of the series runs exists in the lab database")
    position = {run["_id"]: index for index, run in enumerate(runs)}
    activity: dict[str, list[int | None]] = {}
    for row in db[TOPIC_OBSERVATIONS].find({"run_id": {"$in": list(position)}}, {"topic_id": 1, "run_id": 1, "items": 1}):
        activity.setdefault(row["topic_id"], [None] * len(runs))[position[row["run_id"]]] = int(row.get("items") or 0)
    # EVALUATE_TRENDS does not filter by topic namespace, so a lab run also observes the topics of series
    # replayed over the same period; only topics of the series' own namespace belong on the page.
    namespaces = {(run.get("parameters") or {}).get("topic_namespace") for run in runs}
    topics = [_topic(row, activity[row["_id"]]) for row in db[TOPICS].find({"_id": {"$in": list(activity)}})
              if row.get("namespace") in namespaces]
    activity = {topic.topic_id: activity[topic.topic_id] for topic in topics}
    trend_rows = list(db[TRENDS].find({"topic_id": {"$in": list(activity)}, "created_by_run_id": {"$in": list(position)},
                                       "namespace": trend_namespace}))
    observations: dict[str, list[Mapping]] = {}
    for row in db[TREND_OBSERVATIONS].find({"trend_id": {"$in": [row["_id"] for row in trend_rows]}}):
        observations.setdefault(row["trend_id"], []).append(row)
    trends = [_trend(row, observations.get(row["_id"], []), position, len(runs)) for row in trend_rows]
    return SeriesView(name, tuple(_aware(run["evaluated_at"]) for run in runs),
                      tuple(sorted(topics, key=lambda topic: (-topic.runs_seen, -topic.peak, topic.topic_id))),
                      tuple(sorted(trends, key=lambda trend: (trend.first_index, trend.trend_id))))


def render_view(view: SeriesView) -> str:
    """Render the series view as a self-contained HTML document.

    Args:
        view: Series view from `load_view`.

    Returns:
        The HTML page; every value from the database is escaped.
    """

    names = {topic.topic_id: topic.name for topic in view.topics}
    trended = {trend.topic_id for trend in view.trends}
    scope_counts = {scope: sum(topic.scope == scope for topic in view.topics) for scope in SCOPES}
    first, last = (_time(view.run_times[0]), _time(view.run_times[-1])) if view.run_times else ("", "")
    stats = "".join(f"<div><b>{value}</b><span>{label}</span></div>" for value, label in (
        (len(view.run_times), "run"), (len(view.topics), "topic"), (scope_counts["EVENT"], "sự kiện"),
        (scope_counts["GENERAL"], "chủ đề chung"), (scope_counts["NOISE"], "nhiễu"), (len(view.trends), "trend")))
    trend_rows = "".join(_trend_row(trend, names.get(trend.topic_id, trend.topic_id), view.run_times) for trend in view.trends)
    trends = (f"<div class=wrap><table><thead><tr><th>Phát hiện</th><th>Topic</th><th>Trạng thái</th><th>Sóng</th><th>Diễn biến qua các run</th>"
              f"<th>Bài nhiều nhất</th><th>z lớn nhất</th></tr></thead><tbody>{trend_rows}</tbody></table></div>"
              if view.trends else "<p class=lead>Series này chưa có trend nào.</p>")
    filters = "".join(f'<button type=button id="f-{scope.lower()}" data-f="{scope}" aria-pressed=false>{SCOPE_LABELS[scope]}</button>'
                      for scope in SCOPES)
    cards = "".join(_topic_card(topic, topic.topic_id in trended) for topic in view.topics)
    return f"""<!doctype html>
<html lang=vi><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{_e(view.name)}</title><style>{_STYLE}</style></head>
<body><main>
<header><p class=eyebrow>Lab series</p><h1>{_e(view.name)}</h1>
<p class=lead>Kết quả chạy lại {len(view.run_times)} run từ {first} đến {last} (giờ UTC+7). Dữ liệu thí nghiệm trong database lab, không phải production.</p>
<div class=stats>{stats}</div></header>
<section><h2>Trend</h2><p class=lead>Trend do các run của series tạo ra. Mỗi ô là một run, màu là trạng thái của trend ở run đó.</p>
<p class=legend>{_legend()}</p>{trends}</section>
<section><h2>Topic</h2><p class=lead>Xếp theo số run topic xuất hiện. Đường nhỏ là số bài của topic trong mỗi cửa sổ trend. Bấm vào topic để đọc tóm tắt.</p>
<div class=filters role=group aria-label="Lọc theo loại"><button type=button id=f-all data-f="" aria-pressed=true>Tất cả</button>{filters}</div>
<div class=list>{cards}</div></section>
</main><script>{_SCRIPT}</script></body></html>
"""


def _topic(row: Mapping, items: Sequence[int | None]) -> TopicView:
    """Build a topic view from a topic document and its activity."""

    analysis = row.get("analysis") or {}
    return TopicView(row["_id"], analysis.get("name") or row.get("name") or row["_id"], analysis.get("summary"),
                     analysis.get("scope"), tuple(keyword["term"] for keyword in (row.get("keywords") or [])[:8]),
                     tuple(items))


def _trend(row: Mapping, observations: Sequence[Mapping], position: Mapping[str, int], runs: int) -> TrendView:
    """Build a trend view from a trend document and its observations in the series."""

    statuses: list[str | None] = [None] * runs
    peak_items, peak_z = 0, None
    for observation in observations:
        if observation["run_id"] in position:
            statuses[position[observation["run_id"]]] = observation.get("status")
        peak_items = max(peak_items, int(observation.get("items") or 0))
        z = (observation.get("detection") or {}).get("z")
        if z is not None:
            peak_z = z if peak_z is None else max(peak_z, z)
    return TrendView(row["_id"], row["topic_id"], row.get("status") or "", tuple(statuses), peak_items, peak_z, row.get("wave") or 1)


def _trend_row(trend: TrendView, topic_name: str, run_times: Sequence[datetime]) -> str:
    """Render one trend as a table row with a per-run status strip."""

    cells = "".join(f'<i class="c c-{status or "none"}" title="{_time(run_times[index])}: {STATUS_LABELS.get(status, "")}"></i>'
                    for index, status in enumerate(trend.statuses))
    first = _time(run_times[trend.first_index]) if trend.first_index < len(run_times) else ""
    z = f"{trend.peak_z:.1f}" if trend.peak_z is not None else ""
    return (f"<tr><td class=num>{first}</td><td class=tcol>{_e(topic_name)}</td>"
            f"<td><span class='chip st-{_e(trend.status)}'>{_e(STATUS_LABELS.get(trend.status, trend.status))}</span></td>"
            f"<td class=num>{trend.wave}</td>"
            f"<td><span class=strip>{cells}</span></td><td class=num>{trend.peak_items}</td><td class=num>{z}</td></tr>")


def _topic_card(topic: TopicView, has_trend: bool) -> str:
    """Render one topic as a collapsible card with an activity sparkline."""

    scope = topic.scope or "NONE"
    badge = "<span class='chip trend'>có trend</span>" if has_trend else ""
    summary = _e(topic.summary) if topic.summary else "Chưa có tóm tắt (topic chưa được LLM phân tích)."
    return (f'<details class=topic data-scope="{_e(scope)}"><summary><span class=tname>{_e(topic.name)}</span>'
            f"<span class=meta><span class='chip s-{_e(scope)}'>{_e(SCOPE_LABELS.get(topic.scope, topic.scope))}</span>{badge}"
            f"<span class=num>{topic.runs_seen} run</span><span class=num>tối đa {topic.peak} bài</span>{_sparkline(topic.items)}</span>"
            f"</summary><p>{summary}</p><p class=kw>Từ khóa: {_e(', '.join(topic.keywords))}</p><p class=kw>ID: {_e(topic.topic_id)}</p></details>")


def _sparkline(items: Sequence[int | None], width: int = 120, height: int = 22) -> str:
    """Render item counts per run as a small inline SVG polyline; unobserved runs count as zero."""

    if not items:
        return ""
    peak = max((value or 0 for value in items), default=0) or 1
    step = width / max(len(items) - 1, 1)
    points = " ".join(f"{index * step:.1f},{height - 2 - (value or 0) / peak * (height - 4):.1f}" for index, value in enumerate(items))
    return (f'<svg class=spark viewBox="0 0 {width} {height}" width={width} height={height} aria-hidden=true>'
            f'<polyline points="{points}" fill=none stroke=currentColor stroke-width=1.5 /></svg>')


def _legend() -> str:
    """Render the status colour legend."""

    return "".join(f'<span><i class="c c-{status}"></i>{label}</span>' for status, label in STATUS_LABELS.items())


def _time(value: datetime) -> str:
    """Format a time in UTC+7 as `dd/mm HHh`."""

    return _aware(value).astimezone(DISPLAY_ZONE).strftime("%d/%m %Hh")


def _aware(value: datetime) -> datetime:
    """Treat naive times from MongoDB as UTC."""

    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _e(value: object) -> str:
    """Escape a value for HTML text and attributes."""

    return html.escape(str(value), quote=True)


_STYLE = """
:root{--bg:#f5f6f8;--panel:#fff;--fg:#1b222a;--muted:#5b6672;--line:#dce1e7;--accent:#2b62a3;
--event:#1d7a4c;--general:#8a6a17;--noise:#a13c3c;--none:#e6e9ee;
--rising:#d9480f;--peaked:#c2255c;--falling:#e8a33d;--ended:#8c96a3;--candidate:#7aa7d9;--dismissed:#c9ced6;
--sans:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;--mono:ui-monospace,"JetBrains Mono",Menlo,monospace;color-scheme:light}
@media (prefers-color-scheme:dark){:root{--bg:#11151a;--panel:#1a2027;--fg:#e3e8ee;--muted:#97a2ae;--line:#2b333c;--accent:#70a6e6;
--event:#5ac08c;--general:#d6b257;--noise:#e48080;--none:#252c35;--ended:#6b7581;--dismissed:#3a424c;color-scheme:dark}}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.55 var(--sans)}
main{max-width:1040px;margin:0 auto;padding:32px 16px 64px;display:grid;gap:36px}
main>*{min-width:0}td.tcol{min-width:220px}
h1{font-size:1.6rem;margin:0;text-wrap:balance}h2{font-size:1.15rem;margin:0 0 4px}
.eyebrow{margin:0 0 4px;font-size:.75rem;text-transform:uppercase;letter-spacing:.08em;color:var(--muted)}
.lead{color:var(--muted);margin:4px 0 10px;max-width:75ch}
.stats{display:flex;flex-wrap:wrap;gap:28px;margin-top:14px}.stats div{display:grid}
.stats b{font:600 1.4rem var(--mono)}.stats span{color:var(--muted);font-size:.85rem}
.wrap{overflow-x:auto;background:var(--panel);border:1px solid var(--line);border-radius:8px}
table{border-collapse:collapse;width:100%;min-width:760px}th,td{text-align:left;padding:8px 12px;border-bottom:1px solid var(--line);vertical-align:middle}
th{font-size:.72rem;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);font-weight:500}tr:last-child td{border-bottom:0}
.num{font-family:var(--mono);font-variant-numeric:tabular-nums;white-space:nowrap;font-size:.85rem}
.chip{display:inline-block;font-size:.72rem;padding:1px 8px;border-radius:99px;border:1px solid currentColor;white-space:nowrap;font-weight:500}
.s-EVENT{color:var(--event)}.s-GENERAL{color:var(--general)}.s-NOISE{color:var(--noise)}.s-NONE{color:var(--muted)}.trend{color:var(--accent)}
.st-RISING{color:var(--rising)}.st-STABLE,.st-PEAKED{color:var(--peaked)}.st-FALLING{color:var(--falling)}.st-ENDED,.st-DISMISSED,.st-CANDIDATE{color:var(--muted)}
.strip{display:inline-flex;gap:1px}.c{display:inline-block;width:6px;height:16px;border-radius:1px;background:var(--none)}
.legend{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:.8rem;color:var(--muted)}.legend span{display:inline-flex;gap:5px;align-items:center}
.legend .c{height:10px;width:10px}
.c-RISING{background:var(--rising)}.c-STABLE,.c-PEAKED{background:var(--peaked)}.c-FALLING{background:var(--falling)}
.c-ENDED{background:var(--ended)}.c-CANDIDATE{background:var(--candidate)}.c-DISMISSED{background:var(--dismissed)}
.filters{display:flex;flex-wrap:wrap;gap:8px;margin:6px 0 14px}
.filters button{font:inherit;font-size:.85rem;padding:4px 12px;border-radius:6px;border:1px solid var(--line);background:var(--panel);color:var(--fg);cursor:pointer}
.filters button[aria-pressed=true]{border-color:var(--accent);color:var(--accent)}
button:focus-visible,summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.list{display:grid;gap:8px}.topic{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:10px 14px;min-width:0}
.topic summary{cursor:pointer;display:flex;flex-wrap:wrap;gap:6px 12px;align-items:center}
.tname{font-weight:600;flex:1 1 300px;min-width:0}.meta{display:flex;flex-wrap:wrap;gap:6px 12px;align-items:center;color:var(--muted)}
.spark{color:var(--accent)}.topic p{margin:10px 0 0;max-width:80ch}.kw{color:var(--muted);font-size:.85rem}
[hidden]{display:none!important}
"""

_SCRIPT = """
document.querySelectorAll('.filters button').forEach(function (button) {
  button.addEventListener('click', function () {
    document.querySelectorAll('.filters button').forEach(function (other) { other.setAttribute('aria-pressed', other === button); });
    document.querySelectorAll('.topic').forEach(function (topic) {
      topic.hidden = button.dataset.f !== '' && topic.dataset.scope !== button.dataset.f;
    });
  });
});
"""
