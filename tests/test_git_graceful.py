"""A git call that times out must leave no stale index.lock."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

import pytest

from llm_prompts.git import main_sync

if TYPE_CHECKING:
    from pathlib import Path


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.mark.real_io
def test_timed_out_commit_leaves_no_index_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nexec sleep 20\n")
    hook.chmod(0o755)
    (repo / "file").write_text("x")
    _git(repo, "add", "file")
    monkeypatch.setattr(main_sync, "GIT_TIMEOUT", 1)

    result = main_sync.run_git(repo, "commit", "-a", "-m", "x")

    assert result.returncode == main_sync.GIT_TIMED_OUT
    assert not (repo / ".git" / "index.lock").exists()
