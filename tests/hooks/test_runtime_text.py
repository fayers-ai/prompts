"""Tests for update and headless text that follows the session."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import patch

from cline_hooks.core.frontend import FRONTEND_ENV_KEY
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend

from llm_prompts.hooks import reinstall
from llm_prompts.hooks.reinstall import AutoReinstallPlugin, _is_headless

if TYPE_CHECKING:
    from pathlib import Path

    from fai_core import Frontend


def _session(
    monkeypatch: pytest.MonkeyPatch,
    frontend: type[Frontend],
    tmp_path: Path,
) -> None:
    """Make ``frontend`` the session frontend, with an overlay entry."""
    monkeypatch.setenv(FRONTEND_ENV_KEY, frontend.name)
    monkeypatch.setattr(
        "llm_prompts.hooks.reinstall.get_protocol",
        lambda: SimpleNamespace(frontend_spec=SimpleNamespace(name=frontend.name)),
    )
    overlay = tmp_path / "overlay"
    entry = overlay / frontend.name / "extensions" / "entry.ts"
    entry.parent.mkdir(parents=True)
    entry.write_text("// Entry.\n", encoding="utf-8")
    monkeypatch.setattr(
        "llm_prompts.install._discover_overlay_paths", lambda **_: [overlay]
    )


@pytest.fixture(autouse=True)  # ruff: ignore[pytest-fixture-autouse]
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLAUDE_CODE_ENTRYPOINT", raising=False)
    monkeypatch.delenv("LLM_PROMPTS_NO_UPDATE_CHECK", raising=False)


def test_a_headless_hook_call_is_headless_whatever_the_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _session(monkeypatch, new_frontend(monkeypatch), tmp_path)

    assert _is_headless(True)


def test_a_session_frontend_with_a_headless_env_var_is_headless(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch, like=ClaudeCode)
    _session(monkeypatch, copy, tmp_path)
    assert copy.headless_env is not None
    var, values = copy.headless_env
    monkeypatch.setenv(var, min(values))

    assert _is_headless()


def test_another_frontends_headless_var_does_not_make_a_session_headless(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    _session(monkeypatch, copy, tmp_path)
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "sdk-cli")

    assert not _is_headless()


def test_a_headless_task_start_starts_no_update_check(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _session(monkeypatch, new_frontend(monkeypatch), tmp_path)
    monkeypatch.setattr(
        "llm_prompts.tools.skills.commands.refresh_command_skills", lambda: None
    )

    with patch.object(reinstall._ReinstallDebouncer, "refresh_in_background") as ran:
        result = AutoReinstallPlugin().on_hook("TaskStart", task_id="t1", headless=True)

    assert result is None
    assert not ran.called
