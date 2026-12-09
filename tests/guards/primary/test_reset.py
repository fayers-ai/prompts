"""Tests for resets that drop already-landed commits from a primary checkout."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import pytest
from support.git_repo import git as _git

from llm_prompts.guards.primary_checkout import PrimaryCheckoutGuard

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.real_io

RESET = "git reset --hard origin/main"


def _block(directory: Path, command: str) -> str | None:
    result = PrimaryCheckoutGuard().on_hook(
        "PreShell",
        logger=logging.getLogger(__name__),
        workspace_roots=[str(directory)],
        command=command,
        agent_id="fork",
    )
    return None if result is None else str(result.block)


def _blocks(directory: Path, command: str) -> bool:
    return _block(directory, command) is not None


def _commit(directory: Path, name: str) -> None:
    (directory / name).write_text(name)
    _git(directory, "add", name)
    _git(directory, "commit", "-q", "-m", name)


@pytest.fixture
def primary(tmp_path: Path) -> Path:
    """Return a primary checkout one commit ahead, whose patch origin/main holds."""
    path = tmp_path / "primary"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", "origin.git")
    _git(tmp_path, "init", "-q", "-b", "main", str(path))
    _commit(path, "base")
    _git(path, "remote", "add", "origin", str(tmp_path / "origin.git"))
    _git(path, "push", "-q", "-u", "origin", "main")
    _commit(path, "landed")
    other = tmp_path / "other"
    _git(tmp_path, "clone", "-q", str(tmp_path / "origin.git"), str(other))
    _commit(other, "elsewhere")
    (other / "landed").write_text("landed")
    _git(other, "add", "landed")
    _git(other, "commit", "-q", "-m", "landed via review")
    _git(other, "push", "-q", "origin", "main")
    _git(path, "fetch", "-q")
    return path


def test_allows_a_reset_that_drops_only_landed_commits(primary: Path) -> None:
    assert not _blocks(primary, RESET)
    assert not _blocks(primary, "git reset --hard @{u}")


def test_blocks_a_reset_that_drops_a_commit_not_upstream(primary: Path) -> None:
    _commit(primary, "local")
    assert _blocks(primary, RESET)


def test_blocks_a_reset_from_a_tree_that_is_not_clean(primary: Path) -> None:
    (primary / "untracked").write_text("x")
    assert _blocks(primary, RESET)


def test_blocks_a_reset_to_a_target_that_is_not_the_upstream(primary: Path) -> None:
    assert _blocks(primary, "git reset --hard HEAD~1")


def test_blocks_other_reset_modes(primary: Path) -> None:
    assert _blocks(primary, "git reset --soft origin/main")


def test_block_message_says_how_to_drop_landed_commits(primary: Path) -> None:
    _commit(primary, "local")
    assert "git reset --hard @{u}" in (_block(primary, RESET) or "")
