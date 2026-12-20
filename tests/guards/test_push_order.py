"""Tests that each push block names the whole fixed sequence."""

from __future__ import annotations

import logging
import subprocess
from typing import TYPE_CHECKING

import pytest

from llm_prompts.guards.commit_guard import CommitGuard
from llm_prompts.guards.push.review_block import review_block
from llm_prompts.guards.receipts import (
    REVIEW_SCOPED,
    add_review,
    gate_label,
)

if TYPE_CHECKING:
    from pathlib import Path


def _commit_all(path: Path) -> None:
    """Make the path a git repo with every file committed."""
    git = ["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "x", "--allow-empty"], check=True)


def test_a_review_block_starts_the_order_with_the_gate_it_receives() -> None:
    block = review_block("git push", "`make check`")
    assert "Order: git commit, `make check`, pr-review" in block


@pytest.mark.parametrize("action", ["git push", "the push", "readying the PR"])
def test_a_review_block_says_it_is_not_a_permission_denial(action: str) -> None:
    block = review_block(action, "`just`")
    assert (
        "not a permission denial: a reviewer session other than the one that pushes"
        in block
    )


@pytest.mark.real_io
def test_a_repo_without_a_gate_starts_the_order_with_the_tests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.delenv("PI_CONTEXT_TEST_CMD", raising=False)
    block = review_block("git push", gate_label(tmp_path))
    assert "Order: git commit, the tests, pr-review" in block


@pytest.mark.real_io
def test_a_test_run_block_names_the_whole_sequence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, just_on_path: None
) -> None:
    (tmp_path / "justfile").write_text("default:\n", encoding="utf-8")
    _commit_all(tmp_path)
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")
    monkeypatch.delenv("PI_CONTEXT_TEST_CMD", raising=False)
    blocked = CommitGuard().on_hook(
        "PreShell",
        logger=logging.getLogger("test"),
        workspace_roots=[str(tmp_path)],
        command="git push",
    )
    block = str(blocked and blocked.block)
    assert "Order: git commit, `just`, pr-review receipts, git push." in block
    assert "Run it alone in its own shell call, then run git push" in block


@pytest.mark.real_io
def test_a_test_run_block_starts_the_order_with_the_configured_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _commit_all(tmp_path)
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")
    monkeypatch.setenv("PI_CONTEXT_TEST_CMD", "make check")
    blocked = CommitGuard().on_hook(
        "PreShell",
        logger=logging.getLogger("test"),
        workspace_roots=[str(tmp_path)],
        command="git push",
    )
    assert "Order: git commit, `make check`" in str(blocked and blocked.block)


@pytest.mark.real_io
def test_a_push_of_a_missing_ref_names_the_ref_and_the_remote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _commit_all(tmp_path)
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")
    blocked = CommitGuard().on_hook(
        "PreShell",
        logger=logging.getLogger("test"),
        workspace_roots=[str(tmp_path)],
        command="git push fork asks-current",
    )
    assert blocked is not None
    assert "asks-current" in (blocked.block or "")
    assert "fork" in (blocked.block or "")
    assert "pr-review" not in (blocked.block or "")


def test_a_review_block_names_the_installed_filter_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = tmp_path / "skills" / "pr-review" / "filter_findings.py"
    script.parent.mkdir(parents=True)
    script.write_text("", encoding="utf-8")
    dirs = {"agent": {"rules": tmp_path / "rules", "skills": tmp_path / "skills"}}
    monkeypatch.setattr("llm_prompts.install._get_dirs", lambda: dirs)
    block = review_block("git push", "`just`")
    assert f"{script} --scope, then {script} printing []" in block


def test_a_review_block_names_the_session_frontends_filter_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dirs = {}
    for agent in ("other", "session"):
        script = tmp_path / agent / "pr-review" / "filter_findings.py"
        script.parent.mkdir(parents=True)
        script.write_text("", encoding="utf-8")
        dirs[agent] = {"rules": tmp_path / "rules", "skills": tmp_path / agent}
    monkeypatch.setattr("llm_prompts.install._get_dirs", lambda: dirs)
    monkeypatch.setattr("llm_prompts.guards.gate.session_frontend", lambda: "session")
    block = review_block("git push", "`just`")
    assert f"{tmp_path / 'session'}/pr-review/filter_findings.py --scope" in block


def test_a_review_block_without_an_installed_script_names_the_skill_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dirs = {"agent": {"rules": tmp_path / "rules"}}
    monkeypatch.setattr("llm_prompts.install._get_dirs", lambda: dirs)
    block = review_block("git push", "`just`")
    assert "the filter_findings.py script in the pr-review skill's directory" in block


@pytest.mark.real_io
def test_a_review_block_lists_only_the_missing_receipts_with_their_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.setattr(
        "llm_prompts.guards.push.review_block.review_key", lambda *_: "k"
    )
    monkeypatch.setattr(
        "llm_prompts.guards.push.review_block.filter_script", lambda: "F.py"
    )
    add_review(tmp_path, "k", [REVIEW_SCOPED])
    block = review_block("git push", "`just`", tmp_path)
    assert (
        "The reviewer runs `echo '[]' | python3 \"F.py\"` once its review is clean."
        in block
    )
    assert "Missing receipt: scope" not in block


@pytest.mark.real_io
def test_a_review_block_without_the_script_lists_receipts_without_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.setattr(
        "llm_prompts.guards.push.review_block.review_key", lambda *_: "k3"
    )
    monkeypatch.setattr(
        "llm_prompts.guards.push.review_block.filter_script", lambda: None
    )
    block = review_block("git push", "`just`", tmp_path)
    assert "Missing receipt: scope. Missing receipt: clean review." in block
    assert 'python3 "' not in block


@pytest.mark.real_io
def test_a_review_block_lists_the_scope_receipt_when_it_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.setattr(
        "llm_prompts.guards.push.review_block.review_key", lambda *_: "k2"
    )
    monkeypatch.setattr(
        "llm_prompts.guards.push.review_block.filter_script", lambda: "F.py"
    )
    block = review_block("git push", "`just`", tmp_path)
    assert 'Missing receipt: scope. Run `python3 "F.py" --scope` alone' in block
    assert "Missing receipt: clean review." in block


@pytest.mark.real_io
def test_a_review_block_reports_each_pushed_source_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.setattr(
        "llm_prompts.guards.push.review_block.review_key", lambda _, rev: rev
    )
    monkeypatch.setattr(
        "llm_prompts.guards.push.review_block.filter_script", lambda: "F.py"
    )
    block = review_block("git push", "`just`", tmp_path, ["topic", "other"])
    assert "For topic (run the commands from a checkout of topic" in block
    assert "For other (run the commands from a checkout of other" in block
    assert "Missing receipt: scope." in block


@pytest.mark.real_io
def test_a_review_block_for_one_other_ref_names_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.setattr(
        "llm_prompts.guards.push.review_block.review_key", lambda _, rev: rev
    )
    monkeypatch.setattr(
        "llm_prompts.guards.push.review_block.filter_script", lambda: "F.py"
    )
    block = review_block("git push", "`just`", tmp_path, "topic")
    assert "For topic (run the commands from a checkout of topic" in block


@pytest.mark.parametrize("action", ["git push", "the push", "readying the PR"])
def test_a_review_block_opens_with_not_a_permission_denial(action: str) -> None:
    block = review_block(action, "`just`")
    assert block.startswith("Not a permission denial. MUST run the pr-review skill")
    assert "hands the review and the push back to its lead" in block
