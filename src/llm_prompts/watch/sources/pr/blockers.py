"""Which `blocked*` labels and merge conflicts stop a PR from being marked ready."""

from __future__ import annotations

DEPENDENCY_LABEL = "blocked:dependencies"
CONFLICTS_LABEL = "blocked:conflicts"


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


def merge_blockers(labels: list[str], conflicts: bool) -> list[str]:
    """List the blockers of a ready PR, ignoring a possibly stale conflicts label.

    Returns:
        The blocking labels, and "a merge conflict" when `conflicts`.
    """
    return [label for label in blocking_labels(labels) if label != CONFLICTS_LABEL] + [
        "a merge conflict"
    ] * conflicts
