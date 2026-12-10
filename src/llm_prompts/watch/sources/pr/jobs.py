"""Name the jobs and statuses a PR's ci field skips."""

from __future__ import annotations

import re
from typing import Any

from llm_prompts.telemetry_core import read_config
from llm_prompts.watch.core.source import WatchError

ADVISORY_JOBS = {
    ".github/workflows/project-automation.yml": "automate / rebase-queue",
    ".github/workflows/pr-event.yml": "record",
}
DEFAULT_IGNORED_STATUSES = ("codeowner-review",)


def advisory_job(workflow_run: dict[str, Any]) -> str | None:
    """Name the job that runs outside CI in workflow_run's workflow.

    Returns:
        The job name, or None where the workflow has none.
    """
    return ADVISORY_JOBS.get(str(workflow_run.get("path", "")).split("@")[0])


def workflow_run_id(run: dict[str, Any]) -> str | None:
    """Read the id of the workflow run behind check run from its details URL.

    Returns:
        The id, or None where the URL names no workflow run.
    """
    ids = re.search(r"/actions/runs/(\d+)/", run.get("details_url") or "")
    return ids[1] if ids else None


def ignored_statuses() -> set[str]:
    """Read the commit status contexts that wait on a person.

    Returns:
        The contexts from `ignore_statuses` under `[watch]`, else the defaults.

    Raises:
        WatchError: `ignore_statuses` is not a list of strings.
    """
    watch = read_config().get("watch")
    names = watch.get("ignore_statuses") if isinstance(watch, dict) else None
    if names is None:
        return set(DEFAULT_IGNORED_STATUSES)
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise WatchError("`ignore_statuses` under `[watch]` must be a list of strings.")
    return set(names)
