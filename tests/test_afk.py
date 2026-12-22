"""Tests for the AFK state files."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from llm_prompts.guards.review_limit import review_limit
from llm_prompts.pi.afk import afk_active, any_afk, process_start


@pytest.fixture
def afk_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "pi-context" / "afk"
    directory.mkdir(parents=True)
    return directory


@pytest.mark.skipif(process_start(os.getpid()) is None, reason="needs /proc")
def test_a_reused_pid_with_another_start_time_is_not_afk(
    tmp_path: Path, afk_dir: Path
) -> None:
    start = process_start(os.getpid()) or 0
    (afk_dir / "s.pid").write_text(f"{os.getpid()} {start + 1}")
    assert not afk_active(tmp_path)
    (afk_dir / "s.pid").write_text(f"{os.getpid()} {start}")
    assert afk_active(tmp_path)


def test_pi_context_state_dir_holds_the_afk_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = tmp_path / "state"
    (state / "afk").mkdir(parents=True)
    (state / "afk" / "s.pid").write_text(str(os.getpid()))
    monkeypatch.setenv("PI_CONTEXT_STATE_DIR", str(state))
    assert afk_active(tmp_path / "agent")


@pytest.fixture
def mod_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The folder where a Claude Code session's AFK file goes, with no pi AFK state."""
    monkeypatch.delenv("PI_CONTEXT_STATE_DIR", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    directory = tmp_path / "xdg" / "llm-prompts" / "afk"
    directory.mkdir(parents=True)
    return directory


@pytest.fixture
def scaled_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A review limit of 5 with an AFK factor of 2, and an empty pi agent directory."""
    monkeypatch.setattr("llm_prompts.install._pi_agent_dir", lambda: tmp_path / "agent")
    monkeypatch.setattr(
        "llm_prompts.guards.review_limit._configured_review_limit", lambda *_: 5
    )
    monkeypatch.setattr("llm_prompts.guards.review_limit.afk_factor", lambda: 2)


def test_a_claude_code_afk_file_scales_the_review_limit(
    mod_state: Path, scaled_limit: None
) -> None:
    (mod_state / "s1.pid").write_text(str(os.getpid()))
    assert review_limit("owner/repo", ".") == 10


def test_the_review_limit_is_unscaled_with_no_afk_file(
    mod_state: Path, scaled_limit: None
) -> None:
    assert review_limit("owner/repo", ".") == 5


def test_a_dead_process_afk_file_is_not_afk_and_is_removed(mod_state: Path) -> None:
    (mod_state / "s1.pid").write_text("2147483646")
    assert not any_afk(mod_state.parent.parent.parent / "agent")
    assert not (mod_state / "s1.pid").exists()


def test_the_default_state_folder_holds_the_claude_code_afk_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PI_CONTEXT_STATE_DIR", raising=False)
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    directory = Path.home() / ".local" / "state" / "llm-prompts" / "afk"
    directory.mkdir(parents=True)
    (directory / "s1.pid").write_text(str(os.getpid()))
    assert any_afk(tmp_path / "agent")
