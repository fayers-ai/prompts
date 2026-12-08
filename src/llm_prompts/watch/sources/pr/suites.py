"""Settle a PR's ci field from its check suites and its branch's required checks."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from llm_prompts.watch.sources.github_triage import COPILOT_LOGIN

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable


def copilot_review(workflow_run: dict[str, Any]) -> bool:
    """Tell whether a Copilot review started workflow_run.

    Returns:
        True where the run is not the PR's CI.
    """
    return (
        workflow_run.get("event") == "pull_request_review"
        and (workflow_run.get("triggering_actor") or {}).get("login") == COPILOT_LOGIN
    )


def required_checks(rules: list[dict[str, Any]] | None) -> set[str]:
    """List the status check contexts that a branch's rules require.

    Returns:
        The required contexts.
    """
    return {
        check["context"]
        for rule in rules or []
        if rule.get("type") == "required_status_checks"
        for check in rule["parameters"]["required_status_checks"]
    }


def settle_ci(
    ci: str,
    suites: Iterable[dict[str, Any]],
    concluded: Callable[[dict[str, Any], str], bool],
    missing: Callable[[], set[str]],
) -> str:
    """Fail where a workflow failed to start, and hold ci while a check is missing.

    Returns:
        The ci field: `approval` where a workflow waits for a maintainer.
    """
    suites = list(suites)
    if any(concluded(suite, "startup_failure") for suite in suites):
        return "fail"
    if ci in {"pass", "none"} and missing():
        ci = "pending"
    return (
        "approval"
        if ci != "fail" and any(concluded(suite, "action_required") for suite in suites)
        else ci
    )
