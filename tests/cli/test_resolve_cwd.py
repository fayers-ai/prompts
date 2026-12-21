"""``update`` started inside the resolve worktree moves out before it is removed."""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess

import pytest

from llm_prompts.commands.update_cmd import _leave_resolve_worktree
from llm_prompts.git.main_sync import RESOLVE_WORKTREE

pytestmark = pytest.mark.real_io


def test_leaves_resolve_worktree_keeping_relative_only_valid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    git = ["git", "-C", str(repo)]
    subprocess.run([*git, "init", "-q"], check=True)
    for name in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{name}_NAME", "t")
        monkeypatch.setenv(f"GIT_{name}_EMAIL", "t@t")
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    work = repo / ".git" / RESOLVE_WORKTREE
    subprocess.run([*git, "worktree", "add", "-q", "--detach", str(work)], check=True)
    (work / "f.md").write_text("x")
    monkeypatch.chdir(work)
    args = argparse.Namespace(only=[Path("f.md")])
    _leave_resolve_worktree(args)
    assert Path.cwd() == repo.resolve()
    assert args.only[0].read_text() == "x"
