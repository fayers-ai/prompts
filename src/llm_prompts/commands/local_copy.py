"""Pull local sources and copy recorded edits."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING, Any

from llm_prompts.common.exit_reason import Reason, error_kind

if TYPE_CHECKING:
    from collections.abc import Callable, Collection
    from pathlib import Path

    from llm_prompts.git.worktrees import WorktreeEntry

from llm_prompts import cli

from .constants import _OWN_TOOL
from .local_pull import _PullOutcome, _source_test_warnings


def _local_sources(tools: list[dict[str, Any]]) -> dict[str, Path]:
    """Map each local-path tool source that is a git checkout to its checkout."""
    from llm_prompts.tools.setup import _expand, _is_local_path

    sources = {
        str(tool.get("name", "")): _expand(str(tool.get("source", "")))
        for tool in tools
        if _is_local_path(str(tool.get("source", "")))
    }
    return {name: repo for name, repo in sources.items() if (repo / ".git").is_dir()}


def _recorded_sources(
    tools: list[dict[str, Any]], entries: list[WorktreeEntry]
) -> dict[str, Path]:
    """Map each local-path tool source with recorded worktrees to its checkout."""
    from llm_prompts.github.contribute import _repo_key

    recorded = {entry.repo for entry in entries}
    return {
        name: repo
        for name, repo in _local_sources(tools).items()
        if _repo_key(repo) in recorded
    }


def _copy_blocker(repo: Path) -> str | None:
    """Return why ``repo`` cannot take copies of recorded worktrees, or None when it can."""
    from llm_prompts.git.main_sync import _operation_in_progress, run_git

    if (operation := _operation_in_progress(repo)) is not None:
        return f"a {operation} is in progress"
    branch = run_git(repo, "symbolic-ref", "--short", "-q", "HEAD").stdout.strip()
    return (
        None
        if branch == "main"
        else f"{branch or 'no branch'} is checked out, not main"
    )


def _copy_recorded_into(
    name: str, repo: Path, entries: list[WorktreeEntry], test: str = ""
) -> tuple[bool, Reason | None, list[WorktreeEntry]]:
    """Copy the ready worktrees of ``repo`` into its main, then run ``test`` when copying moved main.

    Returns:
        Whether main moved, why copying failed or None, and the updated record entries.
    """
    from llm_prompts.git.main_sync import run_git
    from llm_prompts.github.contribute import (
        _repo_key,
        copy_recorded,
        first_stderr_line,
    )

    key = _repo_key(repo)
    others = [entry for entry in entries if entry.repo != key]
    before = run_git(repo, "rev-parse", "HEAD").stdout
    try:
        status, updated, branch_gone = copy_recorded(
            repo, [entry for entry in entries if entry.repo == key], others, name
        )
    except subprocess.CalledProcessError as error:
        print(
            f"[{name}] copying recorded worktrees failed ({first_stderr_line(error)})"
        )
        return False, "copy_failed", entries
    moved = run_git(repo, "rev-parse", "HEAD").stdout != before
    if name == _OWN_TOOL and (
        pending := [e.branch for e in updated if e.pr_state != "MERGED"]
    ):
        has_copy_code = run_git(
            repo,
            "grep",
            "-q",
            "def copy_recorded",
            "main",
            "--",
            "src/llm_prompts/contribute.py",
            "src/llm_prompts/github/contribute.py",
        )
        if has_copy_code.returncode != 0:
            print(
                f"[{name}] main has no copy-into-main code, so the next update cannot add "
                f"recorded copies: {', '.join(pending)}"
            )
    if status == 0 and moved and test:
        for line in _source_test_warnings(name, repo, test):
            print(line)
    failed: Reason | None = None
    if status != 0:
        failed = "branch_gone" if branch_gone else "copy_failed"
    return moved, failed, others + updated


def _pull_and_copy(
    tools: list[dict[str, Any]],
    entries: list[WorktreeEntry],
    failed: dict[str, Reason],
    kinds: dict[str, str],
) -> tuple[set[str], list[WorktreeEntry]]:
    """Pull every local source, then copy ready worktrees into each main that pulled cleanly.

    Args:
        tools: The configured tool sources.
        entries: The recorded worktrees.
        failed: Collects why each source that could not be pulled or copied failed, by name.
        kinds: Collects the telemetry error kind of each source that could not be pulled, by name.

    Returns:
        The names of the sources that moved and the updated record entries.
    """
    from functools import partial

    from llm_prompts.github.contribute import first_stderr_line, unrecorded_warning
    from llm_prompts.pi.cleanup.herdsman import remove_stale_herdsman_dirs
    from llm_prompts.tools.setup import _run_parallel_ordered

    local = remove_stale_herdsman_dirs(_local_sources(tools))
    recorded = _recorded_sources(tools, entries)
    for name, repo in recorded.items():
        if (blocker := _copy_blocker(repo)) is not None:
            print(f"[{name}] {blocker}")
            failed[name] = "copy_blocked"
    tools = [tool for tool in tools if tool.get("name") not in failed]
    tests = {str(tool.get("name", "")): str(tool.get("test", "")) for tool in tools}
    pulls: list[Callable[[], _PullOutcome]] = [
        partial(
            cli._pull_one_local_source,
            str(tool.get("name", "")),
            str(tool.get("source", "")),
            str(tool.get("test", "")),
            str(tool.get("ref", "")),
        )
        for tool in tools
    ]
    changed: set[str] = set()
    for outcome in _run_parallel_ordered(pulls):
        for line in outcome.messages:
            print(line)
        if outcome.changed:
            changed.add(outcome.name)
        if outcome.failed:
            failed[outcome.name] = outcome.failed
            kinds[outcome.name] = error_kind(
                outcome.failed, "\n".join(outcome.messages)
            )
        elif outcome.name in recorded:
            moved, copy_failed, entries = _copy_recorded_into(
                outcome.name, recorded[outcome.name], entries, tests[outcome.name]
            )
            if copy_failed:
                failed[outcome.name] = copy_failed
            if moved:
                changed.add(outcome.name)
        if not outcome.failed and outcome.name in local:
            try:
                warning = unrecorded_warning(local[outcome.name], entries)
            except subprocess.CalledProcessError as error:
                warning = (
                    f"unrecorded branches not checked ({first_stderr_line(error)})"
                )
            if warning is not None:
                print(f"[{outcome.name}] {warning}")
    return changed, entries


def _pull_local_sources(
    failed: dict[str, Reason] | None = None,
    hold: Collection[str] = (),
    kinds: dict[str, str] | None = None,
) -> set[str]:
    """Pull upstream changes for all local-path tool sources, then copy ready worktrees into each main.

    A stale ``.pi-herdsman/`` folder is removed from the tool checkouts first.

    When another contribute run holds the worktree record, or it is corrupt, every
    local git source is left unpulled and named in ``failed``.

    Args:
        failed: Collects why each tool source that could not be pulled or copied failed, by name.
        hold: Names of tool sources to leave unpulled.
        kinds: Collects the telemetry error kind of each tool source that could not be pulled, by name.

    Returns:
        The names of the tool sources that actually moved.
    """
    from llm_prompts.git import worktrees
    from llm_prompts.tools.setup import _load_config, config_path

    if not config_path().exists():
        return set()

    failed = failed if failed is not None else {}
    tools = [t for t in _load_config() if t.get("name") not in hold]
    path = worktrees.record_path()
    try:
        with worktrees.locked(path):
            entries = worktrees.load_entries(path)
            changed, updated = _pull_and_copy(
                tools, entries, failed, kinds if kinds is not None else {}
            )
            if updated != entries:
                worktrees.save_entries(path, updated)
    except (worktrees.LockHeld, worktrees.CorruptRecord) as error:
        print(error)
        reason: Reason = (
            "record_locked"
            if isinstance(error, worktrees.LockHeld)
            else "record_corrupt"
        )
        failed.update(dict.fromkeys(_local_sources(tools), reason))
        return set()
    return changed
