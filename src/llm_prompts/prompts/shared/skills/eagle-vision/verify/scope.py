"""Warnings of node scopes and test commands that disagree with the repo's files."""

from __future__ import annotations

from pathlib import Path, PurePosixPath
import subprocess
import sys
from typing import TYPE_CHECKING, Any

from ev_gate import TEST_PATH_RE

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping


def is_test_path(path: str) -> bool:
    """Whether a path names a test file."""
    return bool(TEST_PATH_RE.search(f" {path}"))


def git_lines(cwd: Path, *args: str) -> list[str]:
    """The output lines of a git command, none where it fails."""
    try:
        return subprocess.run(
            ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
        ).stdout.splitlines()
    except (subprocess.CalledProcessError, OSError):
        return []


def tracked_files(base: Path) -> list[str]:
    """The files of the repo holding a plan dir, none outside a repo."""
    top = git_lines(base, "rev-parse", "--show-toplevel")
    if not top:
        return []
    return git_lines(
        Path(top[0]), "ls-files", "--cached", "--others", "--exclude-standard"
    )


def missing_file_warnings(
    label: str,
    node: Mapping[str, Any],
    files: list[str],
    by_name: dict[str, list[str]],
) -> list[str]:
    """Warn of a scope file the repo lacks while another file has its name."""
    warnings = []
    for path in dict.fromkeys(files):
        name = PurePosixPath(path).name
        if "." not in name.lstrip(".") or path in by_name.get(name, []):
            continue
        same = [p for p in by_name.get(name, []) if p not in node["deletes"]]
        if same and (is_test_path(path) or len(same) == 1):
            warnings.append(
                f"warning: {label} scope `{path}` is missing but `{same[0]}` "
                "has the same file name: a moved path to fix, "
                "or a new module name that clashes"
            )
    return warnings


def test_command_warnings(
    label: str,
    scope: list[str],
    command: str | None,
    overlaps: Callable[[str, str], bool],
) -> list[str]:
    """Warn of a test file in a node's test command that its scope leaves out."""
    paths = dict.fromkeys(w.partition("::")[0] for w in (command or "").split())
    return [
        f"warning: {label} test command runs `{path}`, outside its scope"
        for path in paths
        if is_test_path(path) and not any(overlaps(path, s) for s in scope)
    ]


def code_warnings(
    base: Path,
    nodes: Mapping[str, Mapping[str, Any]],
    prefix: str,
    scope_file: Callable[[str], str],
    overlaps: Callable[[str, str], bool],
    test_command: Callable[[str], str | None],
) -> list[str]:
    """Warn of node scopes and test commands that disagree with the repo's files."""
    by_name: dict[str, list[str]] = {}
    if any(node["scope"] for node in nodes.values()):
        for path in tracked_files(base):
            by_name.setdefault(PurePosixPath(path).name, []).append(path)
    warnings = []
    for node_id, node in nodes.items():
        label, files = f"{prefix}{node_id}", [scope_file(e) for e in node["scope"]]
        warnings += missing_file_warnings(label, node, files, by_name)
        if node["stage"] != "done":
            warnings += test_command_warnings(
                label, node["scope"], test_command(node_id), overlaps
            )
    return warnings


def report_outside(
    files: list[str],
    scope: list[str],
    outside_scope: Callable[[list[str], list[str]], list[str]],
) -> None:
    """Print the files outside a scope, exiting 1 if there are any."""
    outside = outside_scope(files, scope)
    print(" ".join(outside))
    if outside:
        sys.exit(1)
