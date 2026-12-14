"""Pick the check runs that decide a PR's ci field."""

from __future__ import annotations

from typing import Any


def _job(run: dict[str, Any]) -> tuple[object, ...] | None:
    """Name a check across reruns.

    Returns:
        Its identity, or None where GitHub gave no stable one.
    """
    attempt_key: tuple[object, ...] | None = run.get("attempt_key")
    if attempt_key:
        return attempt_key
    suite = (run.get("check_suite") or {}).get("id")
    external_id = run.get("external_id")
    return (run["name"], suite, external_id) if suite and external_id else None


def _order(run: dict[str, Any]) -> tuple[int, int]:
    return run.get("run_attempt", 0), run["id"]


def _superseded(run: dict[str, Any], runs: list[dict[str, Any]]) -> bool:
    """Check whether a newer run of run's workflow replaced it.

    Returns:
        Whether run was cancelled and a newer run of its workflow has a run of its name.
    """
    workflow = run.get("workflow")
    return (
        run["conclusion"] == "cancelled"
        and workflow is not None
        and any(
            other["name"] == run["name"]
            and other.get("workflow") == workflow
            and other["workflow_run"] > run["workflow_run"]
            for other in runs
        )
    )


def current_runs(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pick each job's runs that decide ci, without superseded runs.

    Returns:
        Each job's latest run, plus its earlier cancelled runs unless the latest
        succeeded.
    """
    runs = [run for run in runs if not _superseded(run, runs)]
    latest: dict[tuple[object, ...], dict[str, Any]] = {}
    for run in runs:
        job = _job(run)
        if job and (job not in latest or _order(run) > _order(latest[job])):
            latest[job] = run
    return [
        run
        for run in runs
        if (job := _job(run)) is None
        or run is latest[job]
        or (run["conclusion"] == "cancelled" and latest[job]["conclusion"] != "success")
    ]


def _name(run: dict[str, Any]) -> tuple[object, object]:
    return run["name"], (run.get("app") or {}).get("id")


def latest_by_name(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep each check name's most recently started run, as GitHub shows it.

    Returns:
        The runs, with older started runs of a name dropped. Cancelled runs and
        runs with no start time stay for current_runs to judge.
    """
    latest: dict[tuple[object, object], tuple[str, int]] = {}
    for run in runs:
        if started := run.get("started_at"):
            key = (started, run.get("id", 0))
            latest[_name(run)] = max(key, latest.get(_name(run), key))
    return [
        run
        for run in runs
        if not run.get("started_at")
        or run.get("conclusion") == "cancelled"
        or (run["started_at"], run.get("id", 0)) == latest[_name(run)]
    ]
