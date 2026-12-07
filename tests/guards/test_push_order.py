"""Tests that each commit and push block names the whole fixed sequence."""

from __future__ import annotations

import logging
import subprocess
from typing import TYPE_CHECKING

import pytest

from llm_prompts.guards.commit_guard import CommitGuard
from llm_prompts.guards.receipts import gate_label, review_block

if TYPE_CHECKING:
    from pathlib import Path


def test_a_review_block_starts_the_order_with_the_gate_it_receives() -> None:
    block = review_block("git push", "`make check`")
    assert "Order: `make check`, git commit" in block


@pytest.mark.real_io
def test_a_repo_without_a_gate_starts_the_order_with_the_tests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.delenv("PI_CONTEXT_TEST_CMD", raising=False)
    block = review_block("git push", gate_label(tmp_path))
    assert "Order: the tests, git commit" in block


@pytest.mark.real_io
def test_a_test_run_block_names_the_whole_sequence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, just_on_path: None
) -> None:
    (tmp_path / "justfile").write_text("default:\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")
    monkeypatch.delenv("PI_CONTEXT_TEST_CMD", raising=False)
    blocked = CommitGuard().on_hook(
        "PreShell",
        logger=logging.getLogger("test"),
        workspace_roots=[str(tmp_path)],
        command="git commit -am x",
    )
    block = str(blocked and blocked.block)
    assert "Order: `just`, git commit, pr-review receipts, git push." in block
    assert "Run it alone in its own shell call, then run git commit" in block


@pytest.mark.real_io
def test_a_test_run_block_starts_the_order_with_the_configured_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")
    monkeypatch.setenv("PI_CONTEXT_TEST_CMD", "make check")
    blocked = CommitGuard().on_hook(
        "PreShell",
        logger=logging.getLogger("test"),
        workspace_roots=[str(tmp_path)],
        command="git commit -am x",
    )
    assert "Order: `make check`, git commit" in str(blocked and blocked.block)
