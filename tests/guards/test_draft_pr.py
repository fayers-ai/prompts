"""Tests for the guard that opens every PR as a draft."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import pytest

from llm_prompts.guards.commit_guard import CommitGuard

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.real_io


def _block(command: str, root: Path) -> str | None:
    """Return CommitGuard's block for a shell line run in the root, else None."""
    result = CommitGuard().on_hook(
        "PreShell",
        logger=logging.getLogger("test"),
        workspace_roots=[str(root)],
        command=command,
    )
    return result.block if result else None


@pytest.mark.parametrize(
    "command",
    ["gh pr create --fill", "gh pr create -t x --draft=false", "cd x && gh pr create"],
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
