"""Score the ETA estimators on finished tasks, one batch at a time."""

from __future__ import annotations

from collections import defaultdict
import json
import math
from statistics import median
from typing import TYPE_CHECKING, Any

from .report import ESTIMATE_ERRORS, render_table
from .table import (
    MIN_RUNS,
    MINUTE_CHECKPOINTS,
    build_table,
    estimate,
    read_actuals,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

# A generic size, not fitted to data.
BATCH_SIZE = MIN_RUNS
OFF_LOW, WITHIN_LOW, WITHIN_HIGH, OFF_HIGH = (limit for limit, _ in ESTIMATE_ERRORS)
NOTE = (
    "Team estimates from members are not scored: old rows lack an owner."
    " Live points set the turns at minute m to turns * m / wall"
    " from the row's own final values."
)

Pair = tuple[float | None, float | None, float]


def walk(
    rows: list[dict[str, Any]],
) -> Iterator[tuple[list[dict[str, Any]], list[dict[str, Any]]]]:
    """Yield each batch in start order with the rows that ended before it began."""
    ordered = sorted(rows, key=lambda row: row["ts"] - row["wallMs"])
    for i in range(0, len(ordered), BATCH_SIZE):
        batch = ordered[i : i + BATCH_SIZE]
        first = batch[0]["ts"] - batch[0]["wallMs"]
        yield batch, [row for row in rows if row["ts"] < first]


def metrics(pairs: list[Pair]) -> dict[str, float | int | None]:
    """Return how the (p50, p80, truth) pairs compare, by share of those estimated."""
    errors = [
        (est / truth, math.log(est / truth))
        for est, _, truth in pairs
        if est is not None and est > 0
    ]
    count = len(errors)
    bounded = [(limit, truth) for _, limit, truth in pairs if limit is not None]
    return {
        "n": len(pairs),
        "coverage": count / len(pairs) if pairs else 0,
        "within": (
            sum(WITHIN_LOW <= r <= WITHIN_HIGH for r, _ in errors) / count
            if count
            else None
        ),
        "off": (
            sum(r > OFF_HIGH or r < OFF_LOW for r, _ in errors) / count
            if count
            else None
        ),
        "medianLogError": median(abs(e) for _, e in errors) if count else None,
        "p80Covered": (
            sum(truth <= limit for limit, truth in bounded) / len(bounded)
            if bounded
            else None
        ),
    }


def _score(
    batch: list[dict[str, Any]], train: list[dict[str, Any]]
) -> dict[tuple[str, str, str], list[Pair]]:
    legacy = build_table(train, legacy=True)
    new = build_table(train)
    scored: dict[tuple[str, str, str], list[Pair]] = defaultdict(list)
    for row in batch:
        key, role = row["key"], row["key"]["role"]
        wall, turns, chars = row["wallMs"] / 60000, row["turns"], row.get("taskChars")
        if wall <= 0:
            continue
        for estimator, value, high in (
            (
                "old",
                estimate(legacy, key),
                estimate(legacy, key, quantile="p80"),
            ),
            (
                "new",
                estimate(new, key, chars=chars),
                estimate(new, key, chars=chars, quantile="p80"),
            ),
            ("recorded", row.get("estimate") or None, None),
        ):
            scored["start", estimator, role].append((value, high, wall))
        limit = estimate(legacy, key, quantile="p80")
        for m in (m for m in MINUTE_CHECKPOINTS if m < wall):
            seen = turns * m / wall
            old = estimate(legacy, key, turns=seen)
            old_high = estimate(legacy, key, turns=seen, quantile="p80")
            if limit is None or m > limit:
                old = old_high = None
            live = {"chars": chars, "turns": seen, "elapsed": m}
            scored["live", "old", role].append((old, old_high, wall - m))
            scored["live", "new", role].append(
                (
                    estimate(new, key, **live),
                    estimate(new, key, **live, quantile="p80"),
                    wall - m,
                )
            )
    return scored


def run(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Return the metrics per point, estimator and role (``all`` for every role)."""
    pairs: dict[tuple[str, str, str], list[Pair]] = defaultdict(list)
    for batch, train in walk(rows):
        for index, scored in _score(batch, train).items():
            pairs[index].extend(scored)
    result: dict[str, Any] = {}
    for (point, estimator, role), scored in sorted(pairs.items()):
        by_role = result.setdefault(point, {}).setdefault(estimator, {})
        by_role[role] = metrics(scored)
        by_role.setdefault("all", [])
        by_role["all"] += scored
    for by_estimator in result.values():
        for by_role in by_estimator.values():
            by_role["all"] = metrics(by_role["all"])
    return result


def _cell(value: float | None, *, share: bool = True) -> str:
    if value is None:
        return "-"
    return f"{value:.0%}" if share else f"{value:.2f}"


def report(*, as_json: bool = False, rows: list[dict[str, Any]] | None = None) -> str:
    """Return the backtest of ``rows``, else of the actuals file."""
    result = run(read_actuals() if rows is None else rows)
    if as_json:
        return json.dumps({**result, "note": NOTE}, indent=1)
    lines = [
        [
            point,
            estimator,
            role,
            str(m["n"]),
            _cell(m["coverage"]),
            _cell(m["within"]),
            _cell(m["off"]),
            _cell(m["medianLogError"], share=False),
            _cell(m["p80Covered"]),
        ]
        for point, by_estimator in result.items()
        for estimator, by_role in by_estimator.items()
        for role, m in sorted(by_role.items(), key=lambda item: item[0] != "all")
    ]
    header = [
        "point",
        "estimator",
        "role",
        "n",
        "covered",
        "0.8-1.25x",
        ">2x off",
        "|ln|",
        "p80 covered",
    ]
    return "\n".join([*render_table(header, lines), "", NOTE])
