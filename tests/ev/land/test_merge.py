"""Tests for the eagle-vision merge runner command."""

from __future__ import annotations

import shutil
import subprocess
import sys
from typing import TYPE_CHECKING

from conftest import (
    GIT_TEST_IDENTITY,
    git_environ,
    point_git_at_decoy,
    skill_script_path,
)
import pytest

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = pytest.mark.real_io

_FOCUS = skill_script_path("eagle-vision", "focus.py")


def _run(cwd: Path, *cmd: str) -> str:
    """Run a command in cwd, returning its stripped stdout."""
    env = git_environ() | GIT_TEST_IDENTITY
    return subprocess.run(
        cmd, cwd=cwd, env=env, check=True, capture_output=True, text=True
    ).stdout.strip()


def test_run_ignores_a_git_dir_inherited_from_the_caller(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A GIT_DIR in the test process never steers the git run in a test repo."""
    decoy_config, before = point_git_at_decoy(tmp_path, monkeypatch)
    repo = tmp_path.resolve() / "repo"
    repo.mkdir()
    _run(repo, "git", "init", "-q")
    _run(repo, "git", "config", "core.bare", "true")
    assert (repo / ".git" / "config").is_file()
    assert decoy_config.read_text() == before


@pytest.fixture
def _clean_logs(tmp_path: Path) -> Iterator[None]:
    """Remove the run logs the merge leaves under /tmp."""
    yield
    plan = tmp_path.resolve() / "repo" / "plan"
    shutil.rmtree(f"/tmp/eagle-vision{plan}", ignore_errors=True)  # ruff: ignore[hardcoded-temp-file]


@pytest.mark.usefixtures("_clean_logs")
def test_merge_rebases_a_done_node_onto_the_target_and_records_its_commit(
    tmp_path: Path,
) -> None:
    """The node's rebased tip lands on main and its done file keeps that sha."""
    repo = tmp_path.resolve() / "repo"
    repo.mkdir()
    plan = repo / "plan"
    git = ["git", "-c", "core.hooksPath=/dev/null"]
    _run(repo, *git, "init", "-q", "-b", "main")
    (repo / ".git" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "info" / "exclude").write_text("/plan/\n")
    (repo / "a.txt").write_text("a\n")
    _run(repo, *git, "add", "-A")
    _run(repo, *git, "commit", "-q", "-m", "initial")
    focus = [sys.executable, str(_FOCUS)]
    _run(repo, *focus, "init", str(plan))
    _run(repo, *focus, "add", str(plan), "alpha")
    work = tmp_path.resolve() / "repo-ev" / "ev1-alpha"
    _run(repo, *git, "worktree", "add", "-q", "-b", "ev/ev1-alpha", str(work), "main")
    (work / "alpha.txt").write_text("alpha\n")
    _run(work, *git, "add", "-A")
    _run(work, *git, "commit", "-q", "-m", "feat: alpha")
    (repo / "b.txt").write_text("b\n")
    _run(repo, *git, "add", "-A")
    _run(repo, *git, "commit", "-q", "-m", "main moves")
    for step in ("start", "built", "pass"):
        _run(repo, *focus, step, str(plan), "alpha")
    flags = ["--wave", "1", "--stamp", "t", "--touched", "."]
    _run(repo, *focus, "merge", str(plan), "join", *flags)
    merged = _run(
        repo,
        *focus,
        "merge",
        str(plan),
        "pkg-.",
        *flags,
        "--nodes",
        "alpha=ev/ev1-alpha",
    )
    sha = _run(repo, *git, "rev-parse", "main")
    assert f"MERGED alpha {sha}" in merged.splitlines()
    assert _run(repo, *git, "log", "--format=%s", "-2").splitlines() == [
        "feat: alpha",
        "main moves",
    ]
    assert f"commit: {sha}\n" in (plan / "nodes" / "done" / "alpha.md").read_text()
