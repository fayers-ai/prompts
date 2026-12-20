"""Block raw `gh` issue creation for the fai repos in `work.own_repos`."""

from __future__ import annotations

from pathlib import Path
import re

from cline_hooks.handlers.commands import extract_commands
from cline_hooks.handlers.search_scope import effective_cwd

from llm_prompts.config.settings import configured_list
from llm_prompts.config.values.repos import is_own
from llm_prompts.guards.shell import gh_calls
from llm_prompts.tools.repos import is_fai_repo, normalize_repo

_ISSUES_PATH = re.compile(
    r"(?:https?://[^/]+/(?:api/v3/)?|/)?repos/[\w.-]+/[\w.-]+/issues/?$"
)
_MESSAGE = (
    "MUST NOT create an issue in {repo} with raw `gh`: "
    "it is a fai repo in `work.own_repos`. "
    "MUST use `fai-prompts issue create -R {repo} --title T --body-file FILE`. "
    "It searches for duplicates and runs the taggers itself."
)


def _creates(words: list[str]) -> bool:
    """Report whether the `gh` words create an issue.

    Returns:
        True for `issue create`, a POST to a repo's issues or a `createIssue` mutation.
    """
    command = gh_calls.command(words)
    if command[:2] == ["issue", "create"]:
        return True
    if command[:1] != ["api"] or not gh_calls.writes(words):
        return False
    if "graphql" in command:
        return any("createIssue" in word for word in command)
    return any(_ISSUES_PATH.fullmatch(word) for word in command)


def raw_issue_block(command: str, root: str = "") -> str | None:
    """Return a block for raw issue creation in a fai repo, else None.

    Blocks only the fai repos that `work.own_repos` matches.

    Returns:
        The block message.
    """
    import bashlex  # type: ignore[import-untyped]
    import bashlex.errors  # type: ignore[import-untyped]

    patterns = configured_list("work.own_repos")
    if not patterns:
        return None
    try:
        commands = extract_commands(bashlex.parse(command))
    except (bashlex.errors.ParsingError, NotImplementedError):
        return None
    for index, cmd in enumerate(commands):
        if cmd.name != "gh" or not _creates(cmd.words):
            continue
        cwd = effective_cwd(commands, index, root or str(Path.cwd()))
        for repo in gh_calls.write_repos(cmd.words, cwd):
            slug = normalize_repo(repo)
            if is_fai_repo(slug) and is_own(slug, patterns):
                return _MESSAGE.format(repo=repo)
    return None
