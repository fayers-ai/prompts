"""Tests that contribute sync titles a new PR from the branch's own commits."""

from __future__ import annotations

import shutil
import subprocess
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

from llm_prompts.git.worktrees import WorktreeEntry
from llm_prompts.github.contribute import sync_push
from llm_prompts.github.contribute.sync_publish import _SyncPublish

if TYPE_CHECKING:
    from pathlib import Path

GIT = shutil.which("git") or "git"


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        [GIT, "-C", str(repo), *args], check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


@pytest.mark.real_io
def test_an_empty_bot_commit_does_not_title_the_pr(
    tmp_path: Path,
) -> None:
    remote = tmp_path / "remote.git"
    subprocess.run([GIT, "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    repo = tmp_path / "repo"
    subprocess.run([GIT, "clone", "-q", str(remote), str(repo)], check=True)
    _git(repo, "config", "user.email", "a@b.c")
    _git(repo, "config", "user.name", "a")
    _git(repo, "checkout", "-q", "-b", "main")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "init")
    _git(repo, "push", "-q", "origin", "main")
    _git(repo, "checkout", "-q", "-b", "feature")
    _git(
        repo, "commit", "-q", "--allow-empty", "-m", "chore(deps): update pi extensions"
    )
    (repo / "f.txt").write_text("x")
    _git(repo, "add", "f.txt")
    _git(repo, "commit", "-q", "-m", "test: add a scenario")
    entry = WorktreeEntry(
        path=str(repo),
        branch="feature",
        repo="ci",
        pr=None,
        pr_state="",
        remote_head="",
    )
    sync = _SyncPublish(repo, [entry], False, "me")
    with patch.object(sync_push, "_open_pr", return_value=(1, False)) as opened:
        sync._open_new(entry, _git(repo, "rev-parse", "feature"), "feature", False)
    assert opened.call_args.args[4] == "test: add a scenario"
