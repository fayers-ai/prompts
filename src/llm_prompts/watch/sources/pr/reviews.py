"""Read a pull request's review state."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from llm_prompts.github.read_cache import cached_read
from llm_prompts.watch.sources.github_triage import COPILOT_LOGIN, _gh

if TYPE_CHECKING:
    from collections.abc import Callable

# Resolving a thread leaves no cheap change signal, so a read is kept this long.
_THREADS_TTL = 15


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
        Whether a non-Copilot reviewer is requested, changes are requested,
        or the PR has fewer approvals than its branch rules require.
    """
    latest = _latest_reviews(reviews)
    humans = [
        reviewer
        for reviewer in pull.get("requested_reviewers") or []
        if reviewer.get("login") != COPILOT_LOGIN
    ]
    return (
        bool(humans or pull.get("requested_teams"))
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


def thread_resolution_required(rules: list[dict[str, Any]] | None) -> bool:
    """Read whether the branch rules require every review thread resolved before merge.

    Returns:
        Whether a ``pull_request`` rule sets ``required_review_thread_resolution``.
    """
    return any(
        rule["parameters"].get("required_review_thread_resolution")
        for rule in rules or []
        if rule.get("type") == "pull_request"
    )


_THREADS_QUERY = (
    "query($owner: String!, $name: String!, $number: Int!) {"
    " repository(owner: $owner, name: $name) { pullRequest(number: $number) {"
    " baseRefName reviewThreads(first: 100) { nodes { isResolved"
    " comments(first: 1) { nodes { url } } } } } } }"
)


def open_threads(slug: str, number: int) -> tuple[str, list[str]]:
    """Read the unresolved review threads of PR ``number`` of ``slug``.

    Returns:
        The PR's base branch and the first comment URL of each unresolved thread.
    """
    owner, name = slug.split("/", 1)
    variables: dict[str, str | int] = {"owner": owner, "name": name, "number": number}
    pull = json.loads(
        cached_read(
            _THREADS_QUERY,
            variables,
            _THREADS_TTL,
            lambda: _gh(
                "api",
                "graphql",
                "-f",
                f"query={_THREADS_QUERY}",
                *(
                    arg
                    for key, value in variables.items()
                    for arg in ("-F", f"{key}={value}")
                ),
            ),
        )
        or "{}"
    )["data"]["repository"]["pullRequest"]
    return pull["baseRefName"], [
        thread["comments"]["nodes"][0]["url"]
        for thread in pull["reviewThreads"]["nodes"]
        if not thread["isResolved"]
    ]


def unresolved_threads(slug: str, number: int) -> list[str]:
    """Read the open review threads of PR ``number`` of ``slug`` that block its merge.

    Returns:
        The first comment URL of each unresolved review thread, or none where
        the base branch rules do not require threads resolved.
    """
    base, threads = open_threads(slug, number)
    if not threads:
        return []
    rules = json.loads(_gh("api", f"repos/{slug}/rules/branches/{base}"))
    return threads if thread_resolution_required(rules) else []
