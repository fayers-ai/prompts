"""Read a pull request's review state."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable


def _latest_reviews(reviews: list[dict[str, Any]]) -> list[str]:
    return list(
        {
            review["user"]["login"]: review["state"]
            for review in reviews
            if review["state"] in {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}
        }.values()
    )


def approved(reviews: list[dict[str, Any]]) -> bool:
    """Read whether a reviewer approved and none has changes requested.

    Returns:
        Whether the PR is approved.
    """
    latest = _latest_reviews(reviews)
    return "APPROVED" in latest and "CHANGES_REQUESTED" not in latest


def review_required(
    pull: dict[str, Any],
    reviews: list[dict[str, Any]],
    rules: Callable[[], list[dict[str, Any]] | None],
) -> bool:
    """Read whether GitHub waits on a review of the PR.

    Returns:
        Whether a reviewer is requested, changes are requested, or the PR has
        fewer approvals than its branch rules require.
    """
    latest = _latest_reviews(reviews)
    return (
        bool(pull.get("requested_reviewers") or pull.get("requested_teams"))
        or "CHANGES_REQUESTED" in latest
        or latest.count("APPROVED")
        < max(
            (
                rule["parameters"].get("required_approving_review_count", 0)
                for rule in rules() or []
                if rule.get("type") == "pull_request"
            ),
            default=0,
        )
    )
