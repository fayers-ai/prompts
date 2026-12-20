"""Report the estimate error and the median size of the finished tasks."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from operator import itemgetter
from statistics import median
from typing import Any

from .table import read_actuals

ESTIMATE_ERRORS = ((0.5, "<0.5"), (0.8, "0.5-0.8"), (1.25, "0.8-1.25"), (2, "1.25-2"))
_BUCKETS = (*(name for _, name in ESTIMATE_ERRORS), ">2")


def _estimate_error(minutes: float, estimate: float | None) -> str:
    """Return the range that a task's minutes fall in, as a share of its estimate."""
    if not estimate:
        return "none"
    share = minutes / estimate
    return next((name for limit, name in ESTIMATE_ERRORS if share < limit), ">2")


def _week(ts: int) -> str:
    year, week, _ = datetime.fromtimestamp(ts / 1000, UTC).isocalendar()
    return f"{year}-W{week:02}"


def render_table(header: list[str], rows: list[list[str]]) -> list[str]:
    """Return the lines of a table with a left-aligned first column."""
    columns = zip(header, *rows, strict=True)
    widths = [max(len(cell) for cell in column) for column in columns]
    return [
        "  ".join(
            cell.ljust(width) if i == 0 else cell.rjust(width)
            for i, (cell, width) in enumerate(zip(line, widths, strict=True))
        ).rstrip()
        for line in (header, *rows)
    ]


def build_report(rows: list[dict[str, Any]] | None = None) -> str:
    """Return the report of ``rows``, else of the actuals file.

    Rows without an estimate count toward the medians only.
    """
    rows = read_actuals() if rows is None else rows
    weeks: dict[str, list[str]] = defaultdict(list)
    types: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in sorted(rows, key=itemgetter("ts")):
        types[row["key"]["type"]].append(row)
        if row["estimate"]:
            weeks[_week(row["ts"])].append(
                _estimate_error(row["wallMs"] / 60_000, row["estimate"])
            )
    error_table = render_table(
        ["week", "runs", *_BUCKETS],
        [
            [week, str(len(errors)), *(str(errors.count(b)) for b in _BUCKETS)]
            for week, errors in weeks.items()
        ],
    )
    size_table = render_table(
        ["type", "runs", "tokens", "minutes"],
        [
            [
                type_,
                str(len(group)),
                f"{median(sum(r['tokens'].values()) for r in group):.0f}",
                f"{median(r['wallMs'] / 60_000 for r in group):.1f}",
            ]
            for type_, group in sorted(types.items())
        ],
    )
    return "\n".join([*error_table, "", *size_table])
