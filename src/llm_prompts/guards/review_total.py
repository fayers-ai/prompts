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
    (
        "reviews",
        "max_queued",
        0,
        (
            "Block gh pr create and contribute ready once this many PRs are"
            " in the repo's merge queue. Whole number. 0 turns it off."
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


QUEUE_ROWS = (
    ".data.repository.pullRequests.nodes[] | select(.mergeQueueEntry != null) | .number"
)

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


def queue_block(
    scope: str, cwd: str, brief: bool = False, number: int | None = None
) -> str | None:
    """Return why a PR in `scope` is refused by a full merge queue, or None.

    ``brief`` gives a one-line form for CLI output instead of the agent-facing text.
    PR ``number``, when already queued, keeps its slot, so it is never refused.
    """
    from .review_limit import QUEUED_PRS_QUERY, _gh, _split_host

    try:
        limit = int(read_config().get("reviews", {}).get("max_queued", 0))
    except (AttributeError, TypeError, ValueError, OSError):
        return None
    if limit < 1:
        return None
    host, owner_repo = _split_host(scope)
    owner, _, name = owner_repo.partition("/")
    found = _gh(
        cwd,
        [
            *("graphql", "--paginate", "-f", f"owner={owner}", "-f", f"name={name}"),
            *("-f", f"query={QUEUED_PRS_QUERY}", "--jq", QUEUE_ROWS),
        ],
        host,
    )
    rows = (found or "").split()
    if found is None or str(number) in rows:
        return None
    count = len(rows)
    if count < limit:
        return None
    state = f"{count} PRs are in the merge queue of {owner_repo}, at limit {limit}"
    if brief:
        return f"{state} (`max_queued` under `[reviews]`)"
    return (
        f"{state}."
        " MUST NOT open a new review until some merge."
        " Only the user raises the limit, with `max_queued`"
        " under `[reviews]` in llm-prompts' config.toml."
    )
