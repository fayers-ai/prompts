"""Add `work.comment_prefix` to a GitHub comment body, or block where it cannot."""

from __future__ import annotations

from pathlib import Path
import re
import shlex
from typing import TYPE_CHECKING

from cline_hooks.core.plugin import HookResult
from cline_hooks.handlers.search_scope import effective_cwd

from llm_prompts.config.settings import configured, configured_list
from llm_prompts.config.values.repos import is_own
from llm_prompts.guards.commit_guard import _parse
from llm_prompts.guards.shell.gh_calls import (
    command as gh_command,
    write_repos,
)
from llm_prompts.guards.shell.nodes import HEREDOC_BODY

if TYPE_CHECKING:
    from cline_hooks.handlers.commands import ParsedCommand

_COMMENT_FORMS = {("issue", "comment"), ("pr", "comment"), ("pr", "review")}
_COMMENT_FLAGS = {"-b": "text", "--body": "text", "-F": "file", "--body-file": "file"}
_FIELD_FLAGS = {"-f": "text", "--raw-field": "text", "-F": "field", "--field": "field"}
_REST_ENDPOINT = re.compile(r"/(?:comments|reviews|replies)(?:/\d+)?")
_MUTATIONS = re.compile(
    r"\bmutation\b.*\b(?:addPullRequestReviewThread|addPullRequestReviewComment"
    r"|updatePullRequestReviewComment|addComment|updateIssueComment"
    r"|addPullRequestReview|submitPullRequestReview)\b",
    re.DOTALL,
)
_SINGLE_QUOTED = re.compile(r"'[^']*'")
_EXPANDS = re.compile(r"[$`\\]")
_STDIN = {"-", "@-"}
_SHORT = 2
_Edit = tuple[int, int, str]
_Body = tuple[str, int, str, str]


def _flag_args(words: list[str], flags: dict[str, str]) -> list[_Body]:
    """Return ``(kind, word index, text before the value, value)`` for each flag."""
    found = []
    for index, word in enumerate(words):
        if word in flags and index + 1 < len(words):
            found.append((flags[word], index + 1, "", words[index + 1]))
        elif word.startswith("--"):
            name, equals, value = word.partition("=")
            if equals and name in flags:
                found.append((flags[name], index, name + equals, value))
        elif len(word) > _SHORT + 1 and word[:_SHORT] in flags:
            found.append((flags[word[:_SHORT]], index, word[:_SHORT], word[_SHORT:]))
    return found


def _field_bodies(words: list[str]) -> list[_Body]:
    """Return the `body=` fields of a `gh api` call, kind `file` for `@file`."""
    found = []
    for kind, index, before, text in _flag_args(words, _FIELD_FLAGS):
        if not text.startswith("body="):
            continue
        value = text.removeprefix("body=")
        if kind == "field" and value.startswith("@"):
            found.append(("file", index, before + "body=@", value[1:]))
        else:
            found.append(("text", index, before + "body=", value))
    return found


def _bodies(command: list[str], words: list[str]) -> list[_Body]:
    """Return the body sources of a `gh` comment or review write, else an empty list."""
    if tuple(command[:2]) in _COMMENT_FORMS:
        found = _flag_args(words, _COMMENT_FLAGS)
    elif command[:1] != ["api"]:
        return []
    elif "graphql" in command:
        found = (
            _field_bodies(words)
            if any(_MUTATIONS.search(word) for word in words)
            else []
        )
    elif any(
        _REST_ENDPOINT.search(word) and not word.startswith("-") and "=" not in word
        for word in words
    ):
        found = _field_bodies(words)
    else:
        return []
    return [
        (
            "stdin" if value in _STDIN or (kind == "text" and "<<" in value) else kind,
            index,
            before,
            value,
        )
        for kind, index, before, value in found
    ]


def _starts(cmd: ParsedCommand, command: str) -> list[int]:
    """Return the source offset where each word of the command starts."""
    starts = []
    end = cmd.name_end
    for word_end in cmd.word_ends:
        start = end
        while command[start].isspace():
            start += 1
        starts.append(start)
        end = word_end
    return starts


def _heredoc_edit(command: str, prefix: str) -> tuple[_Edit | None, bool]:
    """Return the edit that puts the prefix at the start of the one heredoc body.

    Returns:
        The edit, None where the body has the prefix, and whether it is unsafe.
    """
    found = list(HEREDOC_BODY.finditer(command))
    if len(found) != 1:
        return None, True
    match = found[0]
    head = match["op"] + match["rest"]
    if match[0].removeprefix(head).startswith(prefix):
        return None, False
    at = match.start() + len(head)
    quoted = bool(match["quote"] or match["escape"])
    return (at, at, prefix), not quoted and bool(_EXPANDS.search(prefix))


def _plan(
    cmd: ParsedCommand, command: str, cwd: str, prefix: str
) -> tuple[list[_Edit], bool]:
    """Return the edits that add the prefix to the bodies of a `gh` command.

    Returns:
        The edits, and whether a body cannot be rewritten.
    """
    words = cmd.words
    starts = _starts(cmd, command)
    edits: list[_Edit] = []
    blocked = False
    for kind, index, before, value in _bodies(gh_command(words), words):
        if kind == "file":
            try:
                text = (Path(cwd) / value).read_text()
            except (OSError, UnicodeDecodeError):
                text = ""
            blocked |= not text.startswith(prefix)
        elif kind == "stdin":
            edit, unsafe = _heredoc_edit(command, prefix)
            blocked |= unsafe
            if edit and edit not in edits:
                edits.append(edit)
        elif not value.startswith(prefix):
            start, end = starts[index], cmd.word_ends[index]
            source = command[start:end]
            rest = _SINGLE_QUOTED.sub("", source.removeprefix(before))
            if not source.startswith(before) or "$" in rest or "`" in rest:
                blocked = True
            else:
                edits.append((start, end, before + shlex.quote(prefix + value)))
    return edits, blocked


def comment_prefix(command: str, root: str) -> HookResult | None:
    """Return a rewrite that adds the prefix, or a block, for a matching repo.

    Returns:
        The rewrite or block for a comment in a `work.comment_prefix_repos` repo.
    """
    prefix = str(configured("work.comment_prefix"))
    patterns = configured_list("work.comment_prefix_repos")
    if not prefix or not patterns:
        return None
    commands = _parse(command, split=True) or []
    edits: list[_Edit] = []
    blocked = False
    for index, cmd in enumerate(commands):
        if cmd.name != "gh":
            continue
        cwd = effective_cwd(commands, index, root)
        if not any(is_own(repo, patterns) for repo in write_repos(cmd.words, cwd)):
            continue
        more, unsafe = _plan(cmd, command, cwd, prefix)
        edits += more
        blocked |= unsafe
    if blocked:
        return HookResult(
            block=f"Blocked: a comment in this repo MUST start with `{prefix}`."
            " The guard cannot add it to a body in a file, on stdin or from the shell."
            " MUST start the body with it, then run the command again."
        )
    if not edits:
        return None
    for start, end, text in sorted(edits, reverse=True):
        command = command[:start] + text + command[end:]
    return HookResult(
        updated_input={"command": command},
        notes=[f"The guard added the comment prefix `{prefix}` to the body."],
        fallback_notes=[f"MUST start the comment body with `{prefix}`."],
    )
