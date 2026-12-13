"""One cap on the user's open PRs across a group of repos."""

from __future__ import annotations

from fnmatch import fnmatchcase

from llm_prompts.config.values.lists import as_list
from llm_prompts.pi.afk import afk_factor, afk_limit
from llm_prompts.telemetry_core import read_config

TOTAL_SETTINGS = (
    (
        "reviews",
        "max_in_flight_total",
        0,
        (
            "Block gh pr create and contribute once you have this many open PRs"
            " across the repos in total_repos, on top of max_in_flight."
            " Whole number. 0 turns it off."
        ),
    ),
    (
        "reviews",
        "total_repos",
        (),
        (
            "Patterns for the repos that count toward max_in_flight_total,"
            " such as `github.com/my-org/*`."
            " A pattern is text with `*` globs, matched against `host/owner/name`."
        ),
    ),
)
"""The table, key, default and description of each setting."""

SEARCH_PRS = [
    "-X",
    "GET",
    "search/issues",
    "-f",
    "q=is:pr is:open author:@me archived:false",
    "-f",
    "per_page=100",
    "--paginate",
    "--jq",
    '.items[].repository_url | sub(".*/repos/";"")',
]


_HOSTED = 2
"""Slash count in a ``host/owner/name`` scope."""


def _total_limit() -> tuple[int, list[str]]:
    """Return the total limit and the repo patterns, or 0 and none if unusable."""
    try:
        reviews = read_config().get("reviews", {})
        return int(reviews.get("max_in_flight_total", 0)), [
            pattern.lower() for pattern in as_list(reviews.get("total_repos"))
        ]
    except (AttributeError, TypeError, ValueError, OSError):
        return 0, []


def _covered(host: str, repo: str, patterns: list[str]) -> bool:
    name = f"{host or 'github.com'}/{repo}".lower()
    return any(fnmatchcase(name, pattern) for pattern in patterns)


def total_block(scope: str, cwd: str, brief: bool = False) -> str | None:
    """Return why a new PR in ``scope`` (``[host/]owner/name``) is refused, or None.

    ``brief`` gives a one-line form for CLI output instead of the agent-facing text.
    """
    from .review_limit import _afk, _gh

    limit, patterns = _total_limit()
    hosted = scope.count("/") == _HOSTED
    host, _, repo = scope.partition("/") if hosted else ("", "", scope)
    if limit < 1 or not _covered(host, repo, patterns):
        return None
    afk = _afk()
    if afk:
        limit = afk_limit(limit, afk_factor())
    found = _gh(cwd, SEARCH_PRS, host)
    count = sum(_covered(host, name, patterns) for name in (found or "").split())
    if found is None or count < limit:
        return None
    note = f" (x{afk_factor():g} while a session is AFK)" if afk else ""
    state = (
        f"{count} of your reviews across {', '.join(patterns)} are open,"
        f" at the total limit of {limit}{note}"
    )
    if brief:
        return f"{state} (`max_in_flight_total` under `[reviews]`)"
    return (
        f"{state}."
        " MUST NOT open a new review until some merge or close."
        " Only the user raises the limit, with `max_in_flight_total`"
        " under `[reviews]` in llm-prompts' config.toml."
    )
