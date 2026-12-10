"""Tests for the landing steps the primary-checkout block names."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import pytest
from support.git_repo import git as _git

from llm_prompts.guards.primary_checkout import PrimaryCheckoutGuard
from llm_prompts.tools.repos import OWNER, REPO_NAMES

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.real_io

SYNC = "llm-prompts contribute sync"


def _block(tmp_path: Path, remote: str) -> str:
    path = tmp_path / "primary"
    _git(tmp_path, "init", "-q", "-b", "master", str(path))
    _git(path, "remote", "add", "origin", remote)
    result = PrimaryCheckoutGuard().on_hook(
        "PreShell",
        logger=logging.getLogger(__name__),
        workspace_roots=[str(path)],
        command="git commit -m x",
        agent_id="fork",
    )
    assert result is not None
    return str(result.block)


def test_names_the_default_branch_and_pr_flow_in_any_repo(tmp_path: Path) -> None:
    block = _block(tmp_path, "https://github.com/someone/project.git")
    assert "origin/main" not in block
    assert "origin/HEAD" in block
    assert SYNC not in block


def test_names_contribute_sync_in_a_managed_repo(tmp_path: Path) -> None:
    name = min(REPO_NAMES)
    assert SYNC in _block(tmp_path, f"https://github.com/{OWNER}/{name}.git")
