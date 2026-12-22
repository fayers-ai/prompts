"""Tests that a push which sends no commits skips the code-quality gate."""

from __future__ import annotations

import logging
import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

from llm_prompts.guards import commit_guard
from llm_prompts.guards.commit_guard import CommitGuard
from llm_prompts.guards.push import leak_names

if TYPE_CHECKING:
    from pathlib import Path

GIT = shutil.which("git") or "git"
pytestmark = pytest.mark.real_io


def _repo(path: Path) -> Path:
    path.mkdir()
    subprocess.run([GIT, "-C", str(path), "init", "-q"], check=True)
    return path


def _push(repo: Path, command: str) -> None:
    CommitGuard().on_hook(
        "PreShell",
        logger=logging.getLogger(__name__),
        workspace_roots=[str(repo)],
        command=command,
    )


@pytest.mark.parametrize(
    ("command", "runs"),
    [
        ("git push origin --delete topic", 0),
        ("git push -d origin topic", 0),
        ("git push origin HEAD", 1),
        ("git push origin :topic", 0),
        ("git push origin :a :b", 0),
        ("git push --all origin", 1),
        ("git push --branches origin", 1),
        ("git push --mirror origin", 1),
    ],
)
def test_the_quality_gate_runs_only_for_a_push_that_sends_commits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str, runs: int
) -> None:
    calls: list[Path] = []
    monkeypatch.setattr(commit_guard, "_quality_block", calls.append)
    monkeypatch.setattr(commit_guard, "guards_active", lambda: True)
    monkeypatch.setattr(commit_guard, "_unreviewed", lambda *_args: [])
    monkeypatch.setattr(commit_guard, "_push_block", lambda *_args: None)
    monkeypatch.setattr(leak_names, "leak_block", lambda *_args: None)
    monkeypatch.setattr(commit_guard, "_push_remote", lambda *_args: "origin")
    _push(_repo(tmp_path / "repo"), command)
    assert len(calls) == runs
