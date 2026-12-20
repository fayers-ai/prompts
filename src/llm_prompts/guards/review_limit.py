"""Cline-hooks plugin that blocks a new review while too many of the user's reviews in its scope are open."""

from __future__ import annotations

import itertools
import os
import subprocess
from typing import TYPE_CHECKING, cast

from cline_hooks.core.plugin import (
    HookResult,
    collect_contributions,
    hookimpl,
    hookspec,
)
from cline_hooks.core.vocabulary import PluginScope
from cline_hooks.handlers.commands import ParsedCommand, extract_commands
from cline_hooks.handlers.search_scope import effective_cwd

from ..pi.afk import afk_active, afk_factor, afk_limit
from ..telemetry_core import read_config
from .gate import GatePlugin, guards_active
from .review_total import queue_block, total_block

if TYPE_CHECKING:
    import logging

DEFAULT_LIMIT = 5


QUEUED_PRS_QUERY = (
    "query($owner:String!,$name:String!,$endCursor:String){viewer{login}"
    "repository(owner:$owner,name:$name){pullRequests(states:OPEN,first:100,after:$endCursor)"
    "{pageInfo{hasNextPage endCursor}nodes{number author{login}mergeQueueEntry{id}}}}}"
)
QUEUED_PRS_ROWS = (
    ".data as $d | $d.repository.pullRequests.nodes[]"
    " | select(.mergeQueueEntry != null and .author.login == $d.viewer.login) | 1"
)


GH_FAILURES: list[str] = []
"""First stderr line of each `gh api` call that failed since the last `reset_failures`."""


def reset_failures() -> None:
    """Forget the recorded `gh` failures."""
    GH_FAILURES.clear()


def failure_note() -> str | None:
    """Return a warning naming the recorded `gh` failures, or None when there were none."""
    if not GH_FAILURES:
        return None
    return "The review limit could not be checked, so it did not apply: " + "; ".join(
        dict.fromkeys(GH_FAILURES)
    )


def _gh(cwd: str, args: list[str], host: str = "") -> str | None:
    """Return the output of a `gh api` call in the directory, or None when it fails, recording why."""
    try:
        ran = subprocess.run(
            ["gh", "api", *args] + (["--hostname", host] if host else []),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            cwd=cwd,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        GH_FAILURES.append(f"gh api failed: {error}")
        return None
    if ran.returncode != 0:
        lines = (ran.stderr or "").strip().splitlines()
        GH_FAILURES.append(lines[0] if lines else f"gh api exited {ran.returncode}")
        return None
    return ran.stdout.strip()


def _split_host(scope: str) -> tuple[str, str]:
    """Split a scope into its host and ``owner/name``.

    Returns:
        The host, empty when ``scope`` has none, and ``owner/name``.
    """
    host, _, name = scope.partition("/") if scope.count("/") == 2 else ("", "", scope)
    return host, name


def open_pr_count(cwd: str, repo: str) -> int | None:
    """Return the user's open PRs in ``repo`` (``[host/]owner/name``), or None when gh cannot tell.

    Queued PRs are left out only once the plain count reaches the limit.
    A failed queued-PR lookup at the limit also gives None, so the guard does not block.
    """
    host, owner_repo = _split_host(repo)
    login = _gh(cwd, ["-X", "GET", "user", "--jq", ".login"], host)
    authors = login and _gh(
        cwd,
        [
            "-X",
            "GET",
            f"repos/{owner_repo}/pulls?state=open&per_page=100",
            "--jq",
            ".[].user.login",
            "--paginate",
        ],
        host,
    )
    if not login or authors is None:
        return None
    count = authors.split().count(login)
    if count < review_limit(repo, cwd):
        return count
    owner, _, name = owner_repo.partition("/")
    queued = _gh(
        cwd,
        [
            "graphql",
            "--paginate",
            "-f",
            f"owner={owner}",
            "-f",
            f"name={name}",
            "-f",
            f"query={QUEUED_PRS_QUERY}",
            "--jq",
            QUEUED_PRS_ROWS,
        ],
        host,
    )
    return count - len(queued.split()) if queued is not None else None


def open_pr_names(cwd: str, repo: str) -> list[str]:
    """Return ``#<n> (<branch>)`` for each of the user's open PRs in ``repo``, or none when gh cannot tell."""
    host, owner_repo = _split_host(repo)
    login = _gh(cwd, ["-X", "GET", "user", "--jq", ".login"], host)
    rows = login and _gh(
        cwd,
        [
            "-X",
            "GET",
            f"repos/{owner_repo}/pulls?state=open&per_page=100",
            "--jq",
            '.[] | [.user.login, (.number | tostring), .head.ref] | join("\t")',
            "--paginate",
        ],
        host,
    )
    parts = [row.split("\t") for row in (rows or "").splitlines()]
    return [
        f"#{n} ({ref})"
        for who, n, ref in (p for p in parts if len(p) == 3)
        if who == login
    ]


def review_limit(scope: str, cwd: str, afk: bool | None = None) -> int:
    """Return the most reviews the user may have open in ``scope`` from ``cwd``, scaled by the AFK factor while a session is AFK (``afk``, else read from the state files)."""
    limit = _configured_review_limit(scope, cwd)
    return afk_limit(limit, afk_factor()) if (_afk() if afk is None else afk) else limit


def _afk() -> bool:
    from ..install import _pi_agent_dir

    return afk_active(_pi_agent_dir())


def _configured_review_limit(scope: str, cwd: str) -> int:
    from ..config.projects import project_value

    name = _split_host(scope)[1].lower()
    try:
        project = project_value("reviews.max_in_flight", cwd)
        if project is not None:
            return int(project)
        reviews = read_config().get("reviews", {})
        repos = {key.lower(): value for key, value in reviews.get("repos", {}).items()}
        owner = repos.get(
            name.split("/")[0], reviews.get("max_in_flight", DEFAULT_LIMIT)
        )
        return int(repos.get(name, owner))
    except (AttributeError, TypeError, ValueError, OSError):
        return DEFAULT_LIMIT


def limit_block(scope: str, cwd: str, count: int, brief: bool = False) -> str | None:
    """Return why a new review in ``scope`` from ``cwd`` is refused when ``count`` reviews are open, or None under the limit.

    ``brief`` gives a one-line form for CLI output instead of the agent-facing text.
    """
    afk = _afk()
    limit = review_limit(scope, cwd, afk)
    if count < limit:
        return None
    note = f" (x{afk_factor():g} while a session is AFK)" if afk else ""
    state = (
        f"{count} of your reviews in {scope} are open, at the limit of {limit}{note}"
    )
    if brief:
        return f"{state} (`max_in_flight` under `[reviews]`)"
    names = open_pr_names(cwd, scope)
    held = (
        f" Your open PRs there, with any in the merge queue, which do not count: {', '.join(names)}."
        if names
        else ""
    )
    return (
        f"{state}.{held}"
        " The count covers reviews open outside the merge queue."
        " MUST NOT open a new review until some merge, close or enter the merge queue. Updating an open review is allowed."
        " Only the user raises the limit, with `max_in_flight` under"
        f' `[reviews]`, or under `[projects."<path>".reviews]` for a directory, in llm-prompts\' config.toml.'
        " The limit is best effort, so parallel creates can go over it by a few."
    )


def pre_shell_commands(
    hook_name: str, kwargs: dict[str, object]
) -> list[tuple[ParsedCommand, str]]:
    """Return each command of a PreShell call with the directory it runs in."""
    if not guards_active() or hook_name != PluginScope.PRE_SHELL:
        return []
    import bashlex  # type: ignore[import-untyped]
    import bashlex.errors  # type: ignore[import-untyped]

    try:
        commands = extract_commands(
            bashlex.parse(cast("str", kwargs.get("command") or ""))
        )
    except (bashlex.errors.ParsingError, NotImplementedError):
        return []
    roots = cast("list[str]", kwargs.get("workspace_roots") or [])
    return [
        (cmd, effective_cwd(commands, index, roots[0] if roots else os.getcwd()))
        for index, cmd in enumerate(commands)
    ]


class OpenReviewsSpec:
    """Extension point for commands that open reviews."""

    @hookspec
    def open_reviews(self, command: ParsedCommand, cwd: str) -> tuple[str, int] | None:
        """Return the scope key and the user's live open review count where the command opens a review, else None."""
        raise NotImplementedError


class ReviewLimitGuard(GatePlugin):
    """Blocks a new review while the user's open reviews in its scope reach the limit under `[reviews]` in config.toml."""

    hookspecs = OpenReviewsSpec

    @hookimpl
    def open_reviews(self, command: ParsedCommand, cwd: str) -> tuple[str, int] | None:
        """Return the `--repo` or cwd GitHub repo and the user's open PRs in it, for `gh pr create`."""
        if not (
            command.name == "gh"
            and "pr" in command.args
            and command.args[command.args.index("pr") + 1 :][:1] == ["create"]
        ):
            return None
        words = command.words
        named = [
            value
            for word, value in itertools.pairwise(words)
            if word in {"-R", "--repo"}
        ] + [
            word.removeprefix("--repo=") for word in words if word.startswith("--repo=")
        ]
        repo = (
            named[0]
            if named
            else _gh(cwd, ["-X", "GET", "repos/{owner}/{repo}", "--jq", ".full_name"])
        )
        count = open_pr_count(cwd, repo) if repo else None
        return (repo, count) if repo and count is not None else None

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Return a block for a new review at the limit on PreShell, else a warning where a `gh` read failed."""
        reset_failures()
        for cmd, cwd in pre_shell_commands(hook_name, kwargs):
            for scope, count in collect_contributions(
                OpenReviewsSpec.open_reviews, tuple, command=cmd, cwd=cwd
            ):
                block = (
                    limit_block(scope, cwd, count)
                    or total_block(scope, cwd)
                    or queue_block(scope, cwd)
                )
                if block:
                    return HookResult(block=block)
        note = failure_note()
        return HookResult(notes=[note]) if note else None
