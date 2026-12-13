"""Which `blocked*` labels and merge conflicts stop a PR from being marked ready."""

from __future__ import annotations

DEPENDENCY_LABEL = "blocked:dependencies"
CONFLICTS_LABEL = "blocked:conflicts"
CHECKS_LABEL = "blocked:checks"
THREADS_LABEL = "blocked:threads"


def blocking_labels(labels: list[str]) -> list[str]:
    """List the `blocked*` labels except `blocked:dependencies`.

    Returns:
        The blocking labels.
    """
    return [
        label
        for label in labels
        if label.startswith("blocked") and label != DEPENDENCY_LABEL
    ]


def merge_blockers(
    labels: list[str],
    conflicts: bool,
    checks_passed: bool = False,
    threads_live: bool = False,
) -> list[str]:
    """List the blockers of a ready PR, ignoring stale labels.

    The threads label is stale when `threads_live`: the caller reads the threads.

    Returns:
        The blocking labels, and "a merge conflict" when `conflicts`.
    """
    stale = {CONFLICTS_LABEL}
    if checks_passed:
        stale.add(CHECKS_LABEL)
    if threads_live:
        stale.add(THREADS_LABEL)
    return [label for label in blocking_labels(labels) if label not in stale] + [
        "a merge conflict"
    ] * conflicts
