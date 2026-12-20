"""Build the task ETA table from the actuals file."""

from __future__ import annotations

from collections import defaultdict
import json
import math
from operator import itemgetter
import os
from pathlib import Path
import statistics
from typing import Any

CHECKPOINTS = (0, 5, 10, 20, 40, 80, 160, 320)
WINDOW = 50
MIN_RUNS = 5
PRIOR_RUNS = MIN_RUNS
MINUTE_STEPS = 9
MINUTE_CHECKPOINTS = tuple(2**i for i in range(MINUTE_STEPS))
MIN_SIZE_SLOPE = 0
MAX_SIZE_SLOPE = 1


def actuals_file() -> Path:
    """Return the actuals file, in ``$XDG_STATE_HOME`` else ``~/.local/state``."""
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(state) / "llm-prompts" / "eta" / "actuals.jsonl"


def _percentile(sorted_values: list[float], fraction: float) -> float:
    return round(sorted_values[math.ceil(fraction * len(sorted_values)) - 1], 2)


def _remaining(
    row: dict[str, Any], checkpoint: int
) -> tuple[float, float, float] | None:
    """Return the minutes, turns and tokens left, or None if the run ended earlier."""
    turns = row["turns"]
    if turns < checkpoint:
        return None
    left = 1 - checkpoint / turns if turns else 1
    tokens = sum(row["tokens"].values())
    return row["wallMs"] / 60000 * left, turns - checkpoint, tokens * left


def _remaining_after(
    row: dict[str, Any], minutes: int
) -> tuple[float, float, float] | None:
    """Return the minutes, turns and tokens left at ``minutes``, or None if ended."""
    wall = row["wallMs"] / 60000
    if wall <= minutes:
        return None
    left = 1 - minutes / wall
    return wall - minutes, row["turns"] * left, sum(row["tokens"].values()) * left


def _spread(left: list[tuple[float, float, float]]) -> dict[str, Any]:
    return {
        name: {
            "p50": _percentile(sorted(v[i] for v in left), 0.5),
            "p80": _percentile(sorted(v[i] for v in left), 0.8),
        }
        for i, name in enumerate(("minutes", "turns", "tokens"))
    }


def _shrink(raw: float, count: int, parent: float) -> float:
    if raw <= 0 or parent <= 0:
        return parent if raw <= 0 else raw
    return round(
        math.exp(
            (count * math.log(raw) + PRIOR_RUNS * math.log(parent))
            / (count + PRIOR_RUNS)
        ),
        2,
    )


def _shrunk(raw: dict[str, Any], count: int, parent: dict[str, Any]) -> dict[str, Any]:
    return {
        name: {q: _shrink(raw[name][q], count, parent[name][q]) for q in ("p50", "p80")}
        for name in raw
    }


def _entry(
    rows: list[dict[str, Any]],
    parent: dict[str, Any] | None = None,
    *,
    legacy: bool = False,
) -> dict[str, Any] | None:
    grids = (("at", CHECKPOINTS, _remaining),) + (
        () if legacy else (("after", MINUTE_CHECKPOINTS, _remaining_after),)
    )
    entry: dict[str, Any] = {"runs": len(rows)}
    for name, grid, remaining in grids:
        found: dict[str, Any] = {}
        for point in grid:
            left = [v for row in rows if (v := remaining(row, point))]
            above = parent.get(name, {}).get(str(point)) if parent else None
            if legacy or parent is None:
                if len(left) < MIN_RUNS:
                    continue
                found[str(point)] = _spread(left)
            elif left and above:
                found[str(point)] = _shrunk(_spread(left), len(left), above)
        if found:
            entry[name] = found
    if "at" not in entry:
        return None
    sized = [row["taskChars"] for row in rows if row.get("taskChars", 0) > 0]
    if not legacy and sized:
        entry["chars"] = statistics.median(sized)
    return entry


def _size_slope(rows: list[dict[str, Any]]) -> float | None:
    sized = [r for r in rows if r.get("taskChars", 0) > 0 and r["wallMs"] > 0]
    if len(sized) < MIN_RUNS:
        return None
    by_type: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for row in sized:
        by_type[row["key"]["type"]].append(
            (math.log(row["taskChars"]), math.log(row["wallMs"]))
        )
    cross = square = 0.0
    for points in by_type.values():
        mx = sum(x for x, _ in points) / len(points)
        my = sum(y for _, y in points) / len(points)
        cross += sum((x - mx) * (y - my) for x, y in points)
        square += sum((x - mx) ** 2 for x, _ in points)
    if not square:
        return None
    shrunk = cross / square * len(sized) / (len(sized) + PRIOR_RUNS)
    return round(min(MAX_SIZE_SLOPE, max(MIN_SIZE_SLOPE, shrunk)), 4)


def _ids(key: dict[str, Any]) -> list[str]:
    """Return the table ids of a row's key, from most to least specific."""
    parts = [key["type"], key["role"], key.get("agent"), key.get("model")]
    levels = (
        ["key", *parts],
        ["model", key["type"], key["role"], key.get("model")],
        ["type", key["type"], key["role"]],
        ["role", key["role"]],
    )
    return [json.dumps(level, separators=(",", ":")) for level in levels]


def _levels(
    groups: dict[str, list[dict[str, Any]]],
    parents: dict[str, str | None],
    *,
    legacy: bool,
) -> dict[str, Any]:
    table: dict[str, Any] = {}
    for level in ("role", "type", "model", "key"):
        for id_, group in sorted(groups.items()):
            if json.loads(id_)[0] != level:
                continue
            parent = table.get(parents[id_] or "")
            if legacy or level == "role":
                entry = _entry(group, legacy=legacy)
            else:
                entry = _entry(group, parent) if parent else None
            if entry:
                table[id_] = entry
    return table


def build_table(rows: list[dict[str, Any]], *, legacy: bool = False) -> dict[str, Any]:
    """Return the table for the last `WINDOW` rows of each key in ``rows``.

    ``legacy`` leaves out what the table gained after version 1 began: the
    shrinkage, the task sizes and the minute checkpoints.
    """
    by_key: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in sorted(rows, key=itemgetter("ts")):
        by_key[_ids(row["key"])[0]].append(row)
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    parents: dict[str, str | None] = {}
    calls: dict[str, list[int]] = defaultdict(list)
    for kept in by_key.values():
        for row in kept[-WINDOW:]:
            if row["key"].get("model"):
                id_ = json.dumps(
                    [row["key"]["role"], row["key"]["model"]], separators=(",", ":")
                )
                calls[id_].append(row["turns"])
            ids = _ids(row["key"])
            for id_, parent in zip(ids, [*ids[1:], None], strict=True):
                groups[id_].append(row)
                parents[id_] = parent
    table = _levels(groups, parents, legacy=legacy)
    result: dict[str, Any] = {
        "version": 1,
        "checkpoints": list(CHECKPOINTS),
        "rows": dict(sorted(table.items())),
        "calls": {
            id_: {
                "runs": len(turns),
                "p50": _percentile(sorted(turns), 0.5),
                "p80": _percentile(sorted(turns), 0.8),
            }
            for id_, turns in sorted(calls.items())
            if len(turns) >= MIN_RUNS
        },
    }
    if not legacy:
        result["minuteCheckpoints"] = list(MINUTE_CHECKPOINTS)
        slopes = {
            role: slope
            for id_, group in groups.items()
            if json.loads(id_)[0] == "role"
            and (slope := _size_slope(group)) is not None
            for role in [json.loads(id_)[1]]
        }
        if slopes:
            result["sizeSlope"] = dict(sorted(slopes.items()))
    return result


def _interpolate(points: dict[str, Any], x: float) -> float:
    """Return the p50 minutes at ``x``, linear between the points around it."""
    grid = sorted(int(k) for k in points)
    below = [c for c in grid if c <= x]
    above = [c for c in grid if c > x]
    start = points[str(below[-1] if below else grid[0])]["minutes"]["p50"]
    if not below or not above:
        return float(start)
    stop = points[str(above[0])]["minutes"]["p50"]
    return float(start + (stop - start) * (x - below[-1]) / (above[0] - below[-1]))


def estimate(
    table: dict[str, Any],
    key: dict[str, Any],
    *,
    chars: float | None = None,
    turns: float = 0,
    elapsed: float | None = None,
) -> float | None:
    """Return the minutes left (p50) for a run of ``key``, or None with no row.

    ``turns`` and ``elapsed`` (minutes) say how far the run is. ``chars`` is the
    task text length and scales the result when the table knows task sizes.
    """
    rows = [table["rows"].get(id_) for id_ in _ids(key)]
    for i, row in enumerate(rows):
        if not row or not any(int(c) <= turns for c in row["at"]):
            continue
        minutes = _interpolate(row["at"], turns)
        if elapsed is not None and row.get("after"):
            minutes = max(minutes, _interpolate(row["after"], elapsed))
        base = next((r["chars"] for r in rows[i:] if r and "chars" in r), None)
        slope = table.get("sizeSlope", {}).get(key["role"])
        if chars and base and slope is not None:
            minutes *= (chars / base) ** slope
        return minutes
    return None


def ceiling(table: dict[str, Any], key: dict[str, Any]) -> float | None:
    """Return the p80 minutes of a new run of ``key``, or None with no row."""
    for id_ in _ids(key):
        row = table["rows"].get(id_)
        if row and "0" in row["at"]:
            return float(row["at"]["0"]["minutes"]["p80"])
    return None


_MIN_START_MS = 1_577_836_800_000  # 2020-01-01


def _plausible(row: dict[str, Any]) -> bool:
    """Return whether a row has a non-negative wall time that starts after 2020."""
    return bool(row["wallMs"] >= 0 and row["ts"] - row["wallMs"] >= _MIN_START_MS)


def read_actuals() -> list[dict[str, Any]]:
    """Return the rows of the actuals file, none if it does not exist."""
    source = actuals_file()
    if not source.exists():
        return []
    lines = source.read_text().splitlines()
    rows: dict[str, dict[str, Any]] = {}
    for line in lines:
        if not line.strip():
            continue
        row = json.loads(line)
        if row["run"] not in rows and _plausible(row):
            rows[row["run"]] = row
    sizes = source.with_name("task-chars.jsonl")
    if sizes.exists():
        for line in sizes.read_text().splitlines():
            if not line.strip():
                continue
            size = json.loads(line)
            row = rows.get(size["run"])
            if row is not None and "taskChars" not in row:
                row["taskChars"] = size["taskChars"]
    return list(rows.values())


def write_table() -> Path:
    """Write ``table.json`` next to the actuals file.

    Returns:
        The path of the table.
    """
    target = actuals_file().with_name("table.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name("table.json.tmp")
    temp.write_text(json.dumps(build_table(read_actuals()), indent=1) + "\n")
    temp.replace(target)
    return target
