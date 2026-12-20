"""Build the task ETA table from the actuals file."""

from __future__ import annotations

from collections import defaultdict
import json
import math
from operator import itemgetter
import os
from pathlib import Path
from typing import Any

CHECKPOINTS = (0, 5, 10, 20, 40, 80, 160, 320)
WINDOW = 50
MIN_RUNS = 5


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


def _entry(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    at: dict[str, Any] = {}
    for checkpoint in CHECKPOINTS:
        left = [v for row in rows if (v := _remaining(row, checkpoint))]
        if len(left) < MIN_RUNS:
            continue
        at[str(checkpoint)] = {
            name: {
                "p50": _percentile(sorted(v[i] for v in left), 0.5),
                "p80": _percentile(sorted(v[i] for v in left), 0.8),
            }
            for i, name in enumerate(("minutes", "turns", "tokens"))
        }
    return {"runs": len(rows), "at": at} if at else None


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


def build_table(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Return the table for the last `WINDOW` rows of each key in ``rows``."""
    by_key: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in sorted(rows, key=itemgetter("ts")):
        by_key[_ids(row["key"])[0]].append(row)
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    calls: dict[str, list[int]] = defaultdict(list)
    for kept in by_key.values():
        for row in kept[-WINDOW:]:
            if row["key"].get("model"):
                id_ = json.dumps(
                    [row["key"]["role"], row["key"]["model"]], separators=(",", ":")
                )
                calls[id_].append(row["turns"])
            for id_ in _ids(row["key"]):
                groups[id_].append(row)
    table = {
        id_: entry for id_, group in sorted(groups.items()) if (entry := _entry(group))
    }
    return {
        "version": 1,
        "checkpoints": list(CHECKPOINTS),
        "rows": table,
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
