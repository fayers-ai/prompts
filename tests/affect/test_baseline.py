from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
from typing import Any

import baseline
import pytest

NOW = datetime(2026, 1, 10, tzinfo=UTC)
EXPECTED = {
    "repo": "o/r",
    "shard_idx": 1,
    "shard_total": 3,
    "python": "3.13",
    "uv_lock_sha256": "abc",
    "testmon_version": "2.4.2",
    "schema": 1,
}


def run(**over: Any) -> dict[str, Any]:
    base = {
        "id": 7,
        "event": "merge_group",
        "conclusion": "success",
        "head_sha": "base1",
        "path": ".github/workflows/ci.yml",
        "repository": {"full_name": "o/r"},
        "created_at": "2026-01-09T00:00:00Z",
    }
    return base | over


def meta(**over: Any) -> dict[str, Any]:
    base = EXPECTED | {"run_id": 7, "event": "merge_group", "head_sha": "base1"}
    return base | over


def art(**over: Any) -> dict[str, Any]:
    return {"expired": False} | over


def check(m: Any = None, r: Any = None, a: Any = None) -> str | None:
    return baseline.validate(
        json.dumps(meta() if m is None else m) if not isinstance(m, str) else m,
        EXPECTED,
        run() if r is None else r,
        art() if a is None else a,
    )


def test_valid() -> None:
    assert check() is None


@pytest.mark.parametrize(
    ("kw", "word"),
    [
        ({"r": run(event="pull_request")}, "event"),
        ({"r": run(repository={"full_name": "x/y"})}, "repo"),
        ({"r": run(conclusion="failure")}, "conclusion"),
        ({"r": run(path=".github/workflows/other.yml")}, "workflow"),
        ({"a": art(expired=True)}, "expired"),
        ({"m": meta(head_sha="zzz")}, "head_sha"),
        ({"m": meta(run_id=8)}, "run_id"),
        ({"m": meta(shard_total=4)}, "shard_total"),
        ({"m": meta(shard_idx=2)}, "shard_idx"),
        ({"m": meta(uv_lock_sha256="no")}, "uv_lock_sha256"),
        ({"m": meta(python="3.12")}, "python"),
        ({"m": meta(testmon_version="9")}, "testmon_version"),
        ({"m": meta(schema=2)}, "schema"),
        ({"m": meta(event="pull_request")}, "event"),
        ({"m": "not json"}, "json"),
        ({"m": ""}, "json"),
    ],
)
def test_invalid_falls_back_to_full(kw: dict[str, Any], word: str) -> None:
    reason = check(**kw)
    assert reason is not None
    assert word in reason


def test_api_error_means_full() -> None:
    assert baseline.decide(None, EXPECTED, "boom").startswith("full")


def test_pick_prefers_base_sha_over_newer() -> None:
    runs = [
        run(id=1, head_sha="other", created_at="2026-01-09T12:00:00Z"),
        run(id=2, head_sha="base1", created_at="2026-01-05T00:00:00Z"),
    ]
    assert (baseline.pick(runs, "base1", NOW) or {})["id"] == 2


def test_pick_falls_back_to_newest_in_window() -> None:
    runs = [
        run(id=1, head_sha="a", created_at="2026-01-08T00:00:00Z"),
        run(id=2, head_sha="b", created_at="2026-01-09T00:00:00Z"),
        run(id=3, head_sha="c", created_at="2025-12-01T00:00:00Z"),
        run(
            id=4, head_sha="d", created_at="2026-01-09T20:00:00Z", conclusion="failure"
        ),
    ]
    assert (baseline.pick(runs, "none", NOW) or {})["id"] == 2


def test_pick_none_when_too_old() -> None:
    old = (NOW - timedelta(days=8)).isoformat()
    assert baseline.pick([run(created_at=old)], "x", NOW) is None


def test_fetch_runs_pages_until_short_page() -> None:
    pages = {1: [run(id=i) for i in range(100)], 2: [run(id=200)]}
    seen: list[str] = []

    def get(path: str) -> dict[str, Any]:
        seen.append(path)
        return {"workflow_runs": pages[int(path.rsplit("page=", 1)[1])]}

    assert len(baseline.fetch_runs("o/r", get)) == 101
    assert len(seen) == 2


def test_fetch_runs_stops_at_page_cap() -> None:
    calls: list[str] = []

    def get(path: str) -> dict[str, Any]:
        calls.append(path)
        return {"workflow_runs": [run() for _ in range(100)]}

    assert len(baseline.fetch_runs("o/r", get)) == 100 * baseline.MAX_PAGES
    assert len(calls) == baseline.MAX_PAGES


def test_write_then_validate_round_trips(tmp_path: Any, monkeypatch: Any) -> None:
    monkeypatch.chdir(__import__("pathlib").Path(__file__).parents[2])
    file = tmp_path / "baseline.json"
    baseline.main(
        ["write", str(file), "o/r", "7", "1", "merge_group", "base1", "tree", "1", "3"]
    )
    meta = json.loads(file.read_text())
    assert meta["schema"] == 1
    assert meta["run_id"] == 7
    expected = baseline.local_facts("o/r", 1, 3)
    assert baseline.validate(file.read_text(), expected, run(), art()) is None


def test_ci_pytest_job_wiring() -> None:
    from pathlib import Path
    import re

    text = (Path(__file__).parents[2] / ".github/workflows/ci.yml").read_text()
    job = re.split(r"\n  [a-z-]+:\n", text.split("\n  pytest:\n")[1])[0]
    assert "merge_group" in job
    assert "just test-baseline" in job
    assert "just test-cov-affected" in job
    assert "retention-days: 14" in job
    assert "needs.tested-tree.outputs.same" not in job
    assert re.search(
        r"testmon-baseline-\$\{\{ matrix.shard \}\}-of-\$\{\{ strategy.job-total \}\}",
        job,
    )
