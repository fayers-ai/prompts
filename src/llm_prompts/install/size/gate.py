"""Run the source size gate for an install and return what it skipped."""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import TYPE_CHECKING

from llm_prompts.common.cli.display_name import display_name
from llm_prompts.common.console import log
from llm_prompts.common.exit_reason import ExitReason
from llm_prompts.home import state_dir, user_home
from llm_prompts.render.template import _read_text

if TYPE_CHECKING:
    from collections.abc import Container
    from pathlib import Path

    from llm_prompts.size.guard import CheckResult


@dataclass(frozen=True)
class AllExcept:
    """Skip set holding every source except ``kept``.

    ``over_limit`` names the skipped sources that failed the size guard.
    """

    kept: frozenset[Path]
    over_limit: frozenset[Path] = frozenset()

    def __contains__(self, item: object) -> bool:
        return item not in self.kept


def relative_to_roots(path: Path, root: Path) -> str:
    """Return `path` relative to `root`, else its resolved path (an overlay file)."""
    resolved, core = path.resolve(), root.resolve()
    return (
        resolved.relative_to(core).as_posix()
        if resolved.is_relative_to(core)
        else str(resolved)
    )


@dataclass
class SizeGate:
    """What the size gate decided for one install run."""

    all_skipped: frozenset[Path]
    size_failed: bool
    frozen_agents: frozenset[str]
    collection_files: set[Path]
    skip_by_agent: dict[str, Container[Path]]


def run_size_gate(
    only: Path | None,
    root_dir: Path,
    overlay_dirs: list[Path],
    size_baseline: dict[Path, str] | None,
    agents: list[str],
) -> SizeGate:
    """Check prompt source sizes and work out which sources and agents to skip.

    Args:
        only: Source file to reinstall alone, or None for every source.
        root_dir: Core prompts directory.
        overlay_dirs: Overlay prompt directories.
        size_baseline: Source snapshot from before the pull. Violations in files
            changed since then only warn.
        agents: Names of every agent the gate covers.

    Returns:
        The skipped sources, frozen agents and size-check state.
    """
    if only is not None:
        return _gate_one_source(only, agents)
    return _gate_all_sources(root_dir, overlay_dirs, size_baseline)


def _gate_one_source(only: Path, agents: list[str]) -> SizeGate:
    """Gate a single reinstalled source file.

    Returns:
        The gate result, skipping every source but ``only``.
    """
    from llm_prompts.size.guard import check_source

    result = check_source(only, _read_text(only))
    size_failed = not result.passed
    for line in [] if result.passed else result.report.splitlines():
        log("error", line)
    skip: AllExcept = (
        AllExcept(frozenset(), frozenset({only.resolve()}))
        if size_failed
        else AllExcept(frozenset({only.resolve()}))
    )
    return SizeGate(
        frozenset(), size_failed, frozenset(), set(), dict.fromkeys(agents, skip)
    )


def _size_result(size_roots: list[Path]) -> CheckResult:
    """Run the size check, or reuse a pass stamped for these exact sources.

    Returns:
        The size check result.

    Raises:
        ExitReason: A size declaration is invalid.
    """
    from llm_prompts.size.guard import (
        CheckResult,
        check as run_size_check,
        format_report,
        snapshot_sources,
    )

    size_stamp = state_dir("size-check-passed")
    size_files = snapshot_sources(size_roots)
    size_digest = json.dumps(
        [
            str(user_home()),
            *sorted((str(path), digest) for path, digest in size_files.items()),
        ]
    )
    if size_stamp.is_file() and size_stamp.read_text() == size_digest:
        return CheckResult(passed=True, artifacts=[], violations=[], report="")
    size_result = run_size_check(size_roots)
    if not size_result.violations and not size_result.declaration_errors:
        size_stamp.parent.mkdir(parents=True, exist_ok=True)
        size_stamp.write_text(size_digest)
    else:
        size_stamp.unlink(missing_ok=True)
    if size_result.declaration_errors:
        for line in format_report([], size_result.declaration_errors).splitlines():
            log("error", line)
        raise ExitReason("invalid_size_declarations")
    return size_result


def _gate_all_sources(
    root_dir: Path,
    overlay_dirs: list[Path],
    size_baseline: dict[Path, str] | None,
) -> SizeGate:
    """Gate every prompt source and report violations.

    Returns:
        The gate result with the skipped sources and frozen agents.
    """
    from llm_prompts.size.guard import (
        format_report,
        largest_contributors,
        parked_state_lines,
        resolve_skip_set,
        split_by_change,
    )

    size_result = _size_result([root_dir, *overlay_dirs])
    blocking, pulled = split_by_change(size_result.violations, size_baseline)
    skip_sets, frozen_agents = resolve_skip_set(blocking)
    collection_files: set[Path] = set()
    for line in format_report(blocking).splitlines() if blocking else []:
        log("error", line)
    for name in sorted(frozen_agents):
        log(
            "error",
            f"[{display_name(name)}] Frozen: collection_bytes size guard violation",
        )
        for artifact in largest_contributors(size_result.artifacts, name):
            log(
                "error",
                f"[{display_name(name)}] Largest: "
                f"{relative_to_roots(artifact.source, root_dir)} ({artifact.value} B)",
            )
            collection_files.add(artifact.source.resolve())
    if pulled:
        for line in format_report(pulled).splitlines():
            log("warn", line)
        log(
            "warn",
            "Installing anyway as these changed in this update; run "
            "`fai-prompts dev check` once they pass.",
        )
    for line in parked_state_lines(size_result.artifacts):
        log("debug", line)
    for line in size_result.stale:
        log("warn", line)
    return SizeGate(
        all_skipped=frozenset().union(*skip_sets.values()),
        size_failed=False,
        frozen_agents=frozen_agents,
        collection_files=collection_files,
        skip_by_agent=dict(skip_sets),
    )
