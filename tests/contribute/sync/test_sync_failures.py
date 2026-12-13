"""Tests that contribute sync reports a gone branch or a failed fetch cleanly."""

from __future__ import annotations

import shutil
import subprocess
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

from llm_prompts.git.worktrees import WorktreeEntry
from llm_prompts.github.contribute import sync_copy
from llm_prompts.github.contribute.sync_publish import _SyncPublish

if TYPE_CHECKING:
    from pathlib import Path


GIT = shutil.which("git") or "git"


def _git(repo: Path, *args: str) -> None:
    subprocess.run([GIT, "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    subprocess.run([GIT, "init", "-q", "-b", "main", str(path)], check=True)
    _git(path, "config", "user.email", "a@b.c")
    _git(path, "config", "user.name", "a")
    _git(path, "commit", "-q", "--allow-empty", "-m", "init")
    return path


def _sync(repo: Path, branch: str) -> _SyncPublish:
    entry = WorktreeEntry(
        path=str(repo / "gone"),
        branch=branch,
        repo="ci",
        pr=None,
        pr_state="",
        remote_head="",
    )
    return _SyncPublish(repo, [entry], False, "me")


@pytest.mark.real_io
def test_an_entry_whose_branch_is_gone_does_not_hold_an_ended_pr(repo: Path) -> None:
    sync = _sync(repo, "deleted")
    assert sync.holds(sync.entries[0], "0" * 40) is False


@pytest.mark.real_io
def test_a_failed_upstream_fetch_is_reported_with_the_git_message(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sync = _sync(repo, "main")
    error = subprocess.CalledProcessError(1, ["fetch"], stderr="fatal: boom\n")
    with (
        patch.object(sync_copy, "_git_network", side_effect=error),
        patch(
            "llm_prompts.tools.setup.read_config",
            return_value={"tools": [{"source": str(repo)}]},
        ),
    ):
        sync.refresh_upstream()
    assert "fatal: boom" in capsys.readouterr().out
    assert sync.status == 1
