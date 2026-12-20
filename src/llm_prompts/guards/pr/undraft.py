"""Makes a ready PR a draft before a `git push` to its branch."""

from __future__ import annotations

import contextlib
import io
import subprocess
from typing import TYPE_CHECKING

from cline_hooks.core.plugin import HookResult

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from cline_hooks.handlers.commands import ParsedCommand


def undraft_branch(toplevel: Path, branch: str) -> HookResult | None:
    """Make the ready PR on ``branch`` a draft: a note if done, a block if not."""
    from llm_prompts.common.exit_reason import ExitReason
    from llm_prompts.github import contribute
    from llm_prompts.github.unready import run_unready

    try:
        number = contribute._pr_number_of(toplevel, branch)
        if contribute._pr_view(toplevel, number, "isDraft")["isDraft"]:
            return None
    except ValueError:
        return None
    except (ExitReason, subprocess.CalledProcessError) as error:
        if getattr(error, "reason", "") == "no_github_remote":
            return None
        line = (
            contribute.first_stderr_line(error)
            if isinstance(error, subprocess.CalledProcessError)
            else ""
        )
        cause = f": {line}" if line else "."
        block = f"Not pushed: could not check the PR on {branch}{cause}"
        return HookResult(block=block)
    with contextlib.redirect_stdout(io.StringIO()):
        if run_unready(toplevel, number):
            return HookResult(block=f"Not pushed: PR #{number} stays ready.")
    note = (
        f"Before the push, made PR #{number} a draft."
        " Ready it again with contribute ready."
    )
    return HookResult(notes=[note])


def undraft_result(command: ParsedCommand, cwd: str) -> HookResult | None:
    """Make the ready PR of a branch that `git push` targets a draft."""
    from llm_prompts.guards.commit.base import _repo
    from llm_prompts.guards.commit.pushing import _push_refspecs, _push_target
    from llm_prompts.guards.commit.worktree import _git_out
    from llm_prompts.guards.git_directory import git_directory, subcommand_at

    words = command.words
    if (
        command.name != "git"
        or words[subcommand_at(words) :][:1] != ["push"]
        or {"-n", "--dry-run"} & set(words)
        or not (repo := _repo(git_directory([command], 0, [cwd])))
    ):
        return None
    specs = _push_refspecs(repo[0], words)[1]
    if {"--all", "--branches", "--mirror"} & set(words):
        specs = (
            _git_out(repo[0], "for-each-ref", "--format=%(refname:short)", "refs/heads")
            or ""
        ).split()
    targets = (t[1] for spec in specs if (t := _push_target(repo[0], spec)))
    return merge_results(undraft_branch(repo[0], b) for b in targets)


def merge_results(results: Iterable[HookResult | None]) -> HookResult | None:
    """Join the notes of ``results`` and keep the first block."""
    found = [result for result in results if result]
    block = next((result.block for result in found if result.block), None)
    notes = [note for result in found for note in result.notes]
    return HookResult(notes=notes, block=block) if found else None
