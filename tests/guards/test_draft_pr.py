"""Tests for the guard that opens every PR as a draft."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import pytest
from support.git_repo import git

from llm_prompts.guards.commit_guard import CommitGuard
from llm_prompts.tools.repos import OWNER

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.real_io


def _block(command: str, root: Path, origin: str = f"{OWNER}/prompts") -> str | None:
    """Return CommitGuard's block for a line run in a checkout of origin, else None."""
    git(root, "init", "-q")
    git(root, "remote", "add", "origin", f"https://github.com/{origin}.git")
    result = CommitGuard().on_hook(
        "PreShell",
        logger=logging.getLogger("test"),
        workspace_roots=[str(root)],
        command=command,
    )
    return result.block if result else None


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create --fill",
        "gh pr create -t x --draft=false",
        f"cd / && gh pr create -R {OWNER}/hooks",
    ],
)
def test_blocks_a_pr_opened_ready(
    command: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")
    assert "gh pr create --draft" in str(_block(command, tmp_path))


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create --draft --fill",
        "gh pr create -d",
        "gh pr create --draft=true",
        "gh pr create --help",
        "gh pr list",
    ],
)
def test_allows_a_draft_pr(
    command: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")
    assert _block(command, tmp_path) is None


@pytest.mark.parametrize(
    "command", ["gh pr create --fill", "gh pr create -R octo/other --fill"]
)
def test_allows_a_ready_pr_outside_the_contribute_flow(
    command: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")
    origin = "octo/other" if "-R" not in command else f"{OWNER}/prompts"
    assert _block(command, tmp_path, origin) is None


def test_blocks_a_ready_pr_from_a_fork_clone_with_only_an_origin_remote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")
    assert "gh pr create --draft" in str(
        _block("gh pr create --fill", tmp_path, "alice/prompts")
    )
