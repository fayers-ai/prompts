"""Block raw `gh` issue creation for owners in `issues.priority_score`."""

from __future__ import annotations

from pathlib import Path
import re

from cline_hooks.handlers.commands import extract_commands
from cline_hooks.handlers.search_scope import effective_cwd

from llm_prompts.config.settings import configured_list
from llm_prompts.guards.shell import gh_calls

_ISSUES_PATH = re.compile(
    r"(?:https?://[^/]+/(?:api/v3/)?|/)?repos/[\w.-]+/[\w.-]+/issues/?$"
)
_MESSAGE = (
    "MUST NOT create an issue in {repo} with raw `gh`: "
    "its owner is listed in `issues.priority_score`. "
    "MUST use `fai-prompts issue create -R {repo} --title T --body-file FILE "
    "(--flag NAME... | --no-flags) (--effort-flag NAME... | --no-effort-flags) "
    "[--lines N]`."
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
    """Return a block for raw issue creation in a scored owner's repo, else None.

    Returns:
        The block message.
    """
    import bashlex  # type: ignore[import-untyped]
    import bashlex.errors  # type: ignore[import-untyped]

    owners = {name.lower() for name in configured_list("issues.priority_score")}
    if not owners:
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
            if repo.rpartition("/")[0].rpartition("/")[2].lower() in owners:
                return _MESSAGE.format(repo=repo)
    return None
