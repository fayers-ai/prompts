"""Settle a PR's ci field from its check suites and its branch's required checks."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable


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
    """Fail where a workflow failed to start, and hold a pass while a check is missing.

    Returns:
        The ci field: `approval` where a workflow waits for a maintainer.
    """
    suites = list(suites)
    if any(concluded(suite, "startup_failure") for suite in suites):
        return "fail"
    if ci == "pass" and missing():
        ci = "pending"
    return (
        "approval"
        if ci != "fail" and any(concluded(suite, "action_required") for suite in suites)
        else ci
    )
