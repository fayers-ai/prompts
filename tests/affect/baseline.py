"""Pick and validate a testmon baseline for the PR pytest shards.

``baseline.py pick`` and ``baseline.py check`` print ``mode=affected`` or
``mode=full`` for ``$GITHUB_OUTPUT``. Any doubt means a full run.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
import pathlib
import subprocess
import sys
from typing import Any

WORKFLOW = ".github/workflows/ci.yml"
WINDOW = timedelta(days=7)
SCHEMA = 1
# baseline.json fields that must equal this job's own values.
SAME = (
    "repo",
    "shard_idx",
    "shard_total",
    "python",
    "uv_lock_sha256",
    "testmon_version",
    "schema",
)


def _time(run: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))


def pick(
    runs: list[dict[str, Any]], base_sha: str, now: datetime
) -> dict[str, Any] | None:
    """The merge_group run for the PR base, else the newest one in the window."""
    good = [
        r
        for r in runs
        if r.get("event") == "merge_group" and r.get("conclusion") == "success"
    ]
    for run in good:
        if run.get("head_sha") == base_sha:
            return run
    recent = [r for r in good if now - _time(r) <= WINDOW]
    return max(recent, key=_time, default=None)


def validate(
    raw: str, expected: dict[str, Any], run: dict[str, Any], artifact: dict[str, Any]
) -> str | None:
    """None when the baseline is trusted, else why not."""
    try:
        meta = json.loads(raw)
    except ValueError:
        return "baseline.json is missing or not json"
    if not isinstance(meta, dict):
        return "baseline.json is not an object"
    if run.get("repository", {}).get("full_name") != expected["repo"]:
        return "run repo differs"
    if run.get("event") != "merge_group" or meta.get("event") != "merge_group":
        return "event is not merge_group"
    if run.get("conclusion") != "success":
        return "run conclusion is not success"
    if run.get("path") != WORKFLOW:
        return "run workflow differs"
    if artifact.get("expired"):
        return "artifact expired"
    if meta.get("run_id") != run.get("id"):
        return "run_id differs"
    if meta.get("head_sha") != run.get("head_sha"):
        return "head_sha differs"
    for key in SAME:
        if meta.get(key) != expected.get(key):
            return f"{key} differs"
    return None


def decide(
    raw: str | None,
    expected: dict[str, Any],
    error: str | None,
    run: dict[str, Any] | None = None,
    artifact: dict[str, Any] | None = None,
) -> str:
    if error or raw is None or run is None:
        return f"full: {error or 'no baseline'}"
    reason = validate(raw, expected, run, artifact or {})
    return f"full: {reason}" if reason else "affected"


def _gh(path: str) -> dict[str, Any]:
    out = subprocess.run(
        ["gh", "api", path], capture_output=True, text=True, check=True
    ).stdout
    data: dict[str, Any] = json.loads(out)
    return data


def local_facts(repo: str, idx: int, total: int) -> dict[str, Any]:
    """The values a baseline must share with this job."""
    from hashlib import sha256
    from importlib.metadata import version

    return {
        "repo": repo,
        "shard_idx": idx,
        "shard_total": total,
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
        "uv_lock_sha256": sha256(pathlib.Path("uv.lock").open("rb").read()).hexdigest(),
        "testmon_version": version("pytest-testmon"),
        "schema": SCHEMA,
    }


def check(repo: str, run_id: str, file: str, idx: int, total: int) -> str:
    """``mode`` text for a downloaded baseline.json."""
    expected = local_facts(repo, idx, total)
    try:
        raw = pathlib.Path(file).open().read()
    except OSError:
        raw = None
    try:
        run = _gh(f"repos/{repo}/actions/runs/{run_id}")
        name = f"testmon-baseline-{idx}-of-{total}"
        arts = _gh(f"repos/{repo}/actions/runs/{run_id}/artifacts?name={name}")[
            "artifacts"
        ]
    except (subprocess.CalledProcessError, KeyError, ValueError) as err:
        return decide(raw, expected, f"api error: {err}")
    return decide(
        raw,
        expected,
        None if arts else "artifact missing",
        run,
        arts[0] if arts else {},
    )


def write(
    file: str,
    repo: str,
    run_id: str,
    attempt: str,
    event: str,
    head: str,
    tree: str,
    idx: int,
    total: int,
) -> None:
    meta = local_facts(repo, idx, total) | {
        "run_id": int(run_id),
        "run_attempt": int(attempt),
        "event": event,
        "head_sha": head,
        "tree_sha": tree,
    }
    with pathlib.Path(file).open("w") as out:
        json.dump(meta, out, indent=2)


PAGE_SIZE = 100
MAX_PAGES = 5


def fetch_runs(repo: str, get: Any = None) -> list[dict[str, Any]]:
    """Successful merge_group runs, newest first, at most MAX_PAGES pages.

    The search is bounded, so a base run beyond it is not found and the caller
    falls back to the newest run in the window or to a full run.
    """
    get = get or _gh
    runs: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        got = get(
            f"repos/{repo}/actions/workflows/ci.yml/runs?event=merge_group"
            f"&status=success&per_page={PAGE_SIZE}&page={page}"
        )["workflow_runs"]
        runs.extend(got)
        if len(got) < PAGE_SIZE:
            break
    return runs


def main(argv: list[str]) -> int:
    """``pick <repo> <base_sha>`` prints a run id. ``write <file> <repo> <run_id> <attempt> <event> <head> <tree> <idx> <total>`` writes baseline.json. ``check <repo> <run_id> <file> <idx> <total>`` prints a mode."""
    if argv[:1] == ["write"]:
        a = argv
        write(a[1], a[2], a[3], a[4], a[5], a[6], a[7], int(a[8]), int(a[9]))
        return 0
    if argv[:1] == ["check"]:
        print(check(argv[1], argv[2], argv[3], int(argv[4]), int(argv[5])))
        return 0
    if argv[:1] != ["pick"]:
        return 2
    repo, base = argv[1:3]
    try:
        runs = fetch_runs(repo)
    except (subprocess.CalledProcessError, KeyError, ValueError):
        return 0
    chosen = pick(runs, base, datetime.now(UTC))
    if chosen:
        print(chosen["id"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
