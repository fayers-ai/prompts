"""Cline-hooks plugin that blocks commit, PR and issue text that breaks the wording checks."""

from __future__ import annotations

import os
from pathlib import Path
import re
from typing import TYPE_CHECKING, cast

from cline_hooks.core.plugin import HookResult
from cline_hooks.core.vocabulary import PluginScope
from cline_hooks.handlers.search_scope import effective_cwd

from ..size.prompt_lint import lint_text
from .comments.prefix import comment_prefix
from .commit_guard import _parse
from .gate import GatePlugin, guards_active
from .shell.nodes import HEREDOC_BODY
from .tmp.dir import current_temp_dir

if TYPE_CHECKING:
    import logging

    from cline_hooks.handlers.commands import ParsedCommand

BLOCKING_CHECKS = ("banned-word", "non-ascii", "semicolon")
_STDIN = "-"
_TEXT, _FILE = "text", "file"
FIXED_TEXT_STEMS = (
    "body",
    "msg",
    "message",
    "commit",
    "commit-msg",
    "commit-message",
    "pr",
    "pr-body",
    "pr-description",
    "description",
    "summary",
    "notes",
    "issue",
    "issue-body",
    "comment",
    "review",
    "release-notes",
)
# A stem from FIXED_TEXT_STEMS, `-` and `_` alike, with no extension or a short one, so a mktemp template run such as body.gFCqhO passes.
_FIXED_TEXT_NAME = re.compile(
    rf"(?:{'|'.join(FIXED_TEXT_STEMS).replace('-', '[-_]')})(?:\.[a-z]{{1,4}}|\.markdown)?",
    re.IGNORECASE,
)
_COMMIT_FLAGS = {"m": _TEXT, "message": _TEXT, "F": _FILE, "file": _FILE}
_GH_FLAGS = {
    "t": _TEXT,
    "title": _TEXT,
    "b": _TEXT,
    "body": _TEXT,
    "F": _FILE,
    "body-file": _FILE,
}
_FORMS = {
    ("git", "commit"): ("commit message", _COMMIT_FLAGS),
    ("gh", "pr", "create"): ("PR text", _GH_FLAGS),
    ("gh", "pr", "edit"): ("PR text", _GH_FLAGS),
    ("gh", "issue", "create"): ("issue text", _GH_FLAGS),
    ("gh", "issue", "comment"): ("issue text", _GH_FLAGS),
}


def _flag_values(words: list[str], flags: dict[str, str]) -> list[tuple[str, str]]:
    """Return the ``(kind, value)`` of each flag in ``flags`` among the words, for `-x v`, `-xv`, `-qx v`, `--name v` and `--name=v`."""
    found: list[tuple[str, str]] = []
    rest = iter(words)
    for word in rest:
        if word.startswith("--"):
            name, equals, value = word[2:].partition("=")
            if name in flags:
                found.append((flags[name], value if equals else next(rest, "")))
        elif word.startswith("-") and word != _STDIN:
            for position, letter in enumerate(word[1:], 2):
                if letter in flags:
                    found.append((flags[letter], word[position:] or next(rest, "")))
                    break
    return found


def _form(cmd: ParsedCommand) -> tuple[str, dict[str, str], list[str]] | None:
    """Return the text source name, flags and remaining words of a command that carries commit, PR or issue text, or None."""
    words = [cmd.name, *cmd.words]
    for names, (source, flags) in _FORMS.items():
        if tuple(words[: len(names)]) == names:
            return source, flags, words[len(names) :]
    return None


def _file_text(cwd: str, name: str) -> str:
    """Return the text of a file named by a flag, or an empty string where it cannot be read."""
    try:
        return (Path(cwd) / name).read_text()
    except (OSError, UnicodeDecodeError):
        return ""


SNIPPET_CHARS = 80


def _heredoc_bodies(line: str) -> list[str]:
    """Return the body of each heredoc in the shell line."""
    return [
        m[0].removeprefix(m["op"] + m["rest"]).removesuffix(m["word"])
        for m in HEREDOC_BODY.finditer(line)
    ]


def _shared_temp_dirs() -> set[Path]:
    """Return the shared temp dirs of the current environment, read per call."""
    return {Path("/tmp"), current_temp_dir()}


def _shared_temp_name(cwd: str, name: str) -> bool:
    """Return whether the file sits directly in a shared temp dir under a fixed name that another agent may also write."""
    path = Path(cwd) / name
    return (
        not {"$", "`"} & set(name)
        and path.parent in _shared_temp_dirs()
        and _FIXED_TEXT_NAME.fullmatch(path.name) is not None
    )


def shared_temp_files(command: str, root: str) -> list[str]:
    """Return each commit, PR or issue text file in the shell line with a fixed name in a shared temp dir."""
    commands = _parse(command) or []
    return [
        value
        for index, cmd in enumerate(commands)
        if (form := _form(cmd))
        for kind, value in _flag_values(form[2], form[1])
        if kind == _FILE
        and value != _STDIN
        and _shared_temp_name(effective_cwd(commands, index, root), value)
    ]


def _snippet(text: str, number: int) -> str:
    """Return the line, cut to ``SNIPPET_CHARS`` characters."""
    lines = text.splitlines()
    line = lines[number - 1].strip() if 0 < number <= len(lines) else ""
    return line if len(line) <= SNIPPET_CHARS else line[: SNIPPET_CHARS - 3] + "..."


def failures(command: str, root: str) -> list[tuple[str, int, str, str]]:
    """Return ``(source, line number, check, snippet)`` for each blocking check the commit, PR and issue text in the shell line fails."""
    commands = _parse(command, split=True) or []
    texts: list[tuple[str, str]] = []
    for index, cmd in enumerate(commands):
        form = _form(cmd)
        if form is None:
            continue
        source, flags, words = form
        cwd = effective_cwd(commands, index, root)
        for kind, value in _flag_values(words, flags):
            if kind == _FILE and value != _STDIN:
                texts.append((source, _file_text(cwd, value)))
            elif kind == _TEXT or value == _STDIN:
                texts.append((source, value))
    if any("<<" in text or text == _STDIN for _, text in texts):
        texts += [(texts[0][0], body) for body in _heredoc_bodies(command)]
    return [
        (source, number, check, _snippet(text, number))
        for source, text in texts
        for number, check in lint_text(text)
        if check in BLOCKING_CHECKS
    ]


class ArtifactText(GatePlugin):
    """Blocks a commit, PR or issue whose text has a banned word, a non-ASCII character or a semicolon."""

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Return a block naming each failed check and line on PreShell."""
        if not guards_active() or hook_name != PluginScope.PRE_SHELL:
            return None
        roots = cast("list[str]", kwargs.get("workspace_roots") or [])
        command = cast("str", kwargs.get("command") or "")
        root = roots[0] if roots else os.getcwd()
        if shared := shared_temp_files(command, root):
            return HookResult(
                block=f"Blocked: {', '.join(shared)} has a fixed name in the shared temp dir, so another agent may overwrite it."
                " Write the text to a file made by plain `mktemp`, or pass it on stdin with `--body-file -` or `-F -`."
            )
        found = failures(command, root)
        if not found:
            return comment_prefix(command, root)
        return HookResult(
            block="Blocked: this text breaks the wording rules.\n"
            + "\n".join(
                f'  [{check}] {source} at line {number}: "{snippet}" - reword the line.'
                for source, number, check, snippet in dict.fromkeys(found)
            )
        )
