"""Pull local sources and copy recorded edits."""

from __future__ import annotations

from llm_prompts.common.cli.display_name import display_name

import io
import subprocess
import sys
import threading
from typing import TYPE_CHECKING, Any, NamedTuple, TextIO

from llm_prompts.common.exit_reason import Reason, error_kind

if TYPE_CHECKING:
    from llm_prompts.git.worktrees import WorktreeEntry
    from pathlib import Path
    from collections.abc import Callable, Collection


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
            f"[{display_name(name)}] copying recorded worktrees failed ({first_stderr_line(error)})"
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
            "src/llm_prompts",
        )
        if has_copy_code.returncode != 0:
            print(
                f"[{display_name(name)}] main has no copy-into-main code, so the next update cannot add "
                f"recorded copies: {', '.join(pending)}"
            )
    if status == 0 and moved and test:
        for line in _source_test_warnings(name, repo, test):
            print(line)
    failed: Reason | None = None
    if status != 0:
        failed = "branch_gone" if branch_gone else "copy_failed"
    return moved, failed, others + updated


class _ThreadOutput:
    """Write to ``stream``, or to the calling thread's buffer while it has one."""

    def __init__(self, stream: TextIO) -> None:
        self.stream = stream
        self.local = threading.local()

    def write(self, text: str) -> int:
        if (buffer := getattr(self.local, "buffer", None)) is None:
            return self.stream.write(text)
        buffer.write(text)
        return len(text)

    def flush(self) -> None:
        self.stream.flush()

    def isatty(self) -> bool:
        return self.stream.isatty()

    def captured[T](self, step: Callable[[], T]) -> tuple[T, str]:
        """Run ``step`` and return its result with what it printed on this thread."""
        self.local.buffer = io.StringIO()
        try:
            return step(), self.local.buffer.getvalue()
        finally:
            del self.local.buffer


class _SourceSteps(NamedTuple):
    pull: _PullOutcome
    moved: bool = False
    copy_failed: Reason | None = None
    entries: list[WorktreeEntry] | None = None


def _source_steps(
    tool: dict[str, Any],
    recorded: dict[str, Path],
    local: dict[str, Path],
    entries: list[WorktreeEntry],
) -> _SourceSteps:
    """Pull one source, copy its ready worktrees into its main, then warn about its unrecorded branches."""
    from llm_prompts.github.contribute import first_stderr_line, unrecorded_warning

    name, test = str(tool.get("name", "")), str(tool.get("test", ""))
    outcome = cli._pull_one_local_source(
        name, str(tool.get("source", "")), test, str(tool.get("ref", ""))
    )
    if outcome.failed:
        return _SourceSteps(outcome)
    steps = _SourceSteps(outcome)
    if name in recorded:
        moved, copy_failed, entries = _copy_recorded_into(
            name, recorded[name], entries, test
        )
        steps = _SourceSteps(outcome, moved, copy_failed, entries)
    if name in local:
        try:
            warning = unrecorded_warning(local[name], entries, name)
        except subprocess.CalledProcessError as error:
            warning = f"unrecorded branches not checked ({first_stderr_line(error)})"
        if warning is not None:
            print(f"[{display_name(name)}] {warning}")
    return steps


def _pull_and_copy(
    tools: list[dict[str, Any]],
    entries: list[WorktreeEntry],
    failed: dict[str, Reason],
    kinds: dict[str, str],
) -> tuple[set[str], list[WorktreeEntry]]:
    """Pull every local source, then copy ready worktrees into each main that pulled cleanly, one thread per source.

    Each source's lines print together, in config order.

    Args:
        tools: The configured tool sources.
        entries: The recorded worktrees.
        failed: Collects why each source that could not be pulled or copied failed, by name.
        kinds: Collects the telemetry error kind of each source that could not be pulled, by name.

    Returns:
        The names of the sources that moved and the updated record entries.
    """
    from functools import partial

    from llm_prompts.github.contribute import _repo_key
    from llm_prompts.pi.cleanup.herdsman import remove_stale_herdsman_dirs
    from llm_prompts.tools.setup import _run_parallel_ordered

    local = remove_stale_herdsman_dirs(_local_sources(tools))
    recorded = _recorded_sources(tools, entries)
    for name, repo in recorded.items():
        if (blocker := _copy_blocker(repo)) is not None:
            print(f"[{display_name(name)}] {blocker}")
            failed[name] = "copy_blocked"
    output = _ThreadOutput(sys.stdout)
    sys.stdout = output
    try:
        results = _run_parallel_ordered(
            [
                partial(
                    output.captured,
                    partial(_source_steps, tool, recorded, local, entries),
                )
                for tool in tools
                if tool.get("name") not in failed
            ]
        )
    finally:
        sys.stdout = output.stream
    changed: set[str] = set()
    for steps, printed in results:
        outcome = steps.pull
        for line in outcome.messages:
            print(line)
        print(printed, end="")
        if outcome.changed or steps.moved:
            changed.add(outcome.name)
        if outcome.failed:
            failed[outcome.name] = outcome.failed
            kinds[outcome.name] = error_kind(
                outcome.failed, "\n".join(outcome.messages)
            )
        if steps.copy_failed:
            failed[outcome.name] = steps.copy_failed
        if steps.entries is not None:
            key = _repo_key(recorded[outcome.name])
            entries = [e for e in entries if e.repo != key] + [
                e for e in steps.entries if e.repo == key
            ]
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
