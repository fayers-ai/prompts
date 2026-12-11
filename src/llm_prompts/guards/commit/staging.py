"""staging helpers of the commit guard."""

from __future__ import annotations

import os
import subprocess
from typing import TYPE_CHECKING, Any

from llm_prompts.guards.git_directory import git_directory, subcommand_at
from llm_prompts.guards.options import COMMIT_OPTIONS, OptionSpec
from llm_prompts.guards.shell.nodes import shell_nodes

if TYPE_CHECKING:
    from pathlib import Path

    from cline_hooks.handlers.commands import (
        ParsedCommand,
    )


from .base import _repo

_WHOLE_TREE_ADD_OPTIONS = frozenset({"all", "update"})


_PARTIAL_ADD_OPTIONS = frozenset(
    {"dry-run", "patch", "intent-to-add", "refresh"}
    | {"ignore-removal", "no-all", "pathspec-from-file"}
)


_INDEX_EDITING_ADD_OPTIONS = frozenset({"interactive", "edit"})


_UNSAFE_STEP_KINDS = frozenset(
    {"assignment", "commandsubstitution", "processsubstitution"}
)


_ADD_SHORT_OPTIONS = {
    "n": "dry-run",
    "v": "verbose",
    "i": "interactive",
    "p": "patch",
    "e": "edit",
    "f": "force",
    "u": "update",
    "N": "intent-to-add",
    "A": "all",
}


_ADD_OPTIONS = OptionSpec(
    _ADD_SHORT_OPTIONS,
    (
        *_ADD_SHORT_OPTIONS.values(),
        *("renormalize", "ignore-removal", "refresh", "ignore-errors"),
        *("ignore-missing", "sparse", "chmod", "pathspec-from-file"),
        "pathspec-file-nul",
    ),
    frozenset({"chmod", "pathspec-from-file"}),
)


_RM_SHORT_OPTIONS = {"n": "dry-run", "r": "recursive", "f": "force", "q": "quiet"}


_RM_OPTIONS = OptionSpec(
    _RM_SHORT_OPTIONS,
    (
        *_RM_SHORT_OPTIONS.values(),
        *("cached", "ignore-unmatch", "sparse", "pathspec-from-file"),
        "pathspec-file-nul",
    ),
    frozenset({"pathspec-from-file"}),
)


def _removed_earlier(
    command: str,
    commands: list[ParsedCommand],
    index: int,
    roots: list[str],
    toplevel: Path,
) -> set[str]:
    """Return the repo-relative names of the tracked files that the `git rm` steps right before the command at ``index`` delete from disk, in the repo at ``toplevel``.

    Only `git rm`, `git add` and `cd` steps may sit between such a removal and the command, in a line of simple commands joined to it by `&&`.
    A negated step, or one with an assignment or a substitution, ends the scan. A dry run, a removal from the index alone or one with a glob counts for none.
    """
    removed: set[str] = set()
    steps = _chained_steps(command, index)
    if steps is None:
        return removed
    for earlier in reversed(range(index)):
        cmd = commands[earlier]
        if (
            steps[earlier].kind != "command"
            or _kinds(steps[earlier]) & _UNSAFE_STEP_KINDS
        ):
            break
        if cmd.name == "cd":
            continue
        words = cmd.words[subcommand_at(cmd.words) :]
        if cmd.name != "git" or words[:1] not in (["rm"], ["add"]):
            break
        directory = git_directory(commands, earlier, roots)
        repo = _repo(directory)
        parsed = _RM_OPTIONS.parse(words[1:])
        if words[0] == "add" or not repo or repo[0] != toplevel or not parsed:
            continue
        if (
            parsed[1]
            and not parsed[0] & {"dry-run", "cached", "pathspec-from-file"}
            and not any(set(pathspec) & set("*?[") for pathspec in parsed[1])
        ):
            removed |= _ls_files(directory, "--", *parsed[1])
    return removed


def _and_chain(command: str, count: int) -> list[Any] | None:
    """Return the bashlex nodes of the line's first ``count`` simple commands, or None unless `&&` alone joins them."""
    nodes = shell_nodes(command)
    if nodes is None or len(nodes) != 1:
        return None
    parts = nodes[0].parts if nodes[0].kind == "list" else [nodes[0]]
    leading = parts[: 2 * count - 1]
    commands = leading[::2]
    return (
        commands
        if len(commands) == count
        and all(part.kind == "command" for part in commands)
        and all(part.kind == "operator" and part.op == "&&" for part in leading[1::2])
        else None
    )


def _kinds(node: Any) -> set[str]:
    """Return the kinds of the bashlex node and of every node inside it, leaving out a `$(cat <<EOF ...)` substitution, which only prints its heredoc."""
    import bashlex.ast  # type: ignore[import-untyped]

    kinds: set[str] = set()

    class Collect(bashlex.ast.nodevisitor):  # type: ignore[misc]
        def visitnode(self, n: Any) -> None:
            parts = getattr(getattr(n, "command", None), "parts", [])
            if not (
                n.kind == "commandsubstitution"
                and [part.kind for part in parts] == ["word", "redirect"]
                and parts[0].word == "cat"
                and parts[1].type in ("<<", "<<-")
            ):
                kinds.add(n.kind)

    Collect().visit(node)
    return kinds


def _ls_files(directory: str, *args: str) -> set[str]:
    """Return the repo-relative names `git ls-files` lists in the directory, or none where it fails."""
    listed = subprocess.run(
        ["git", "-C", directory, "ls-files", "--full-name", "-z", *args],
        capture_output=True,
        check=False,
    )
    return (
        {name for name in os.fsdecode(listed.stdout).split("\0") if name}
        if listed.returncode == 0
        else set()
    )


def _named(names: set[str]) -> str:
    """Return the names as a list of code spans, with undecodable bytes escaped."""
    return ", ".join(
        f"`{os.fsencode(name).decode(errors='backslashreplace')}`"
        for name in sorted(names)
    )


def _stage(toplevel: Path, names: set[str]) -> bool:
    """Stage the names in the repo and report whether git accepted them."""
    pathspecs = [f":(literal){name}" for name in sorted(names)]
    return not subprocess.run(
        ["git", "-C", str(toplevel), "add", "--", *pathspecs],
        capture_output=True,
        check=False,
    ).returncode


def _chained_steps(command: str, index: int) -> list[Any] | None:
    """Return the bashlex nodes of the line's simple commands up to the one at ``index``, or None unless `&&` alone joins them and that command has no assignment or substitution."""
    steps = _and_chain(command, index + 1)
    if steps is None or _kinds(steps[index]) & _UNSAFE_STEP_KINDS:
        return None
    return steps


def _left_out(directory: str, words: list[str], names: set[str]) -> set[str]:
    """Return the names a `git commit` with the arguments leaves out of the commit, by its pathspecs."""
    parsed = COMMIT_OPTIONS.parse(words)
    if parsed is None or "pathspec-from-file" in parsed[0]:
        return names
    options, pathspecs = parsed
    if not pathspecs or "include" in options:
        return set()
    return names - _ls_files(directory, "--", *pathspecs)


def _staged_by_commit(directory: str, words: list[str]) -> set[str]:
    """Return the repo-relative names of the tracked, changed files that a `git commit -a` with the arguments stages."""
    parsed = COMMIT_OPTIONS.parse(words)
    if parsed is None or "all" not in parsed[0] or parsed[1]:
        return set()
    return _ls_files(directory, "-m", "--", ":/")


def _added_earlier(
    command: str,
    commands: list[ParsedCommand],
    index: int,
    roots: list[str],
    toplevel: Path,
) -> set[str]:
    """Return the repo-relative names of the tracked, changed files that the `git add` steps right before the command at ``index`` stage in full.

    Only `git add` and `cd` steps may sit between such an add and the command, in a line of simple commands joined to it by `&&`.
    An add that edits the index by hand counts for none.
    Neither does any add before a step, or the command itself, with an assignment or a substitution.
    """
    added: set[str] = set()
    steps = _chained_steps(command, index)
    if steps is None:
        return added
    for earlier in reversed(range(index)):
        cmd = commands[earlier]
        if _kinds(steps[earlier]) & _UNSAFE_STEP_KINDS:
            break
        if cmd.name == "cd":
            continue
        words = cmd.words[subcommand_at(cmd.words) :]
        if cmd.name != "git" or words[:1] != ["add"]:
            break
        directory = git_directory(commands, earlier, roots)
        repo = _repo(directory)
        parsed = _ADD_OPTIONS.parse(words[1:])
        if not parsed or parsed[0] & _INDEX_EDITING_ADD_OPTIONS:
            break
        if not repo or repo[0] != toplevel:
            continue
        options, pathspecs = parsed
        if options & _PARTIAL_ADD_OPTIONS or not (
            pathspecs or options & _WHOLE_TREE_ADD_OPTIONS
        ):
            continue
        added |= _ls_files(directory, "-m", "--", *(pathspecs or [":/"]))
    return added
