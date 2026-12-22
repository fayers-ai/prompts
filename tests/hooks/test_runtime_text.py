"""Tests for update, headless and skill-owner text that follows the session."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import patch

from cline_hooks.core.frontend import FRONTEND_ENV_KEY
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend

from llm_prompts.hooks import reinstall
from llm_prompts.hooks.gates.skill_owner import skill_owner_block
from llm_prompts.hooks.headless_block import HeadlessBlock
from llm_prompts.hooks.reinstall import AutoReinstallPlugin, _is_headless
from llm_prompts.tools import auto_update_result

if TYPE_CHECKING:
    from pathlib import Path

    from cline_hooks.core.plugin import HookResult
    from fai_core import Frontend

RELOAD_TOOL = "reload_now"
NEW_SESSION = "start a new session"


def _session(
    monkeypatch: pytest.MonkeyPatch,
    frontend: type[Frontend],
    tmp_path: Path,
    header: str = "",
) -> None:
    """Make ``frontend`` the session frontend, its overlay entry holding ``header``."""
    monkeypatch.setenv(FRONTEND_ENV_KEY, frontend.name)
    monkeypatch.setattr(
        "llm_prompts.hooks.reinstall.get_protocol",
        lambda: SimpleNamespace(frontend_spec=SimpleNamespace(name=frontend.name)),
    )
    overlay = tmp_path / "overlay"
    entry = overlay / frontend.name / "extensions" / "entry.ts"
    entry.parent.mkdir(parents=True)
    entry.write_text(f"// Entry.\n{header}\n", encoding="utf-8")
    monkeypatch.setattr(
        "llm_prompts.install._discover_overlay_paths", lambda **_: [overlay]
    )


@pytest.fixture(autouse=True)  # ruff: ignore[pytest-fixture-autouse]
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLAUDE_CODE_ENTRYPOINT", raising=False)
    monkeypatch.delenv("LLM_PROMPTS_NO_UPDATE_CHECK", raising=False)


def _update_ended_note(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    result = tmp_path / "auto-update-result.json"
    result.write_text(
        json.dumps({"ended": 10.0, "reason": None, "version": "1.2.3"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(auto_update_result, "_file", lambda: result)
    note = auto_update_result.note_since(0.0)
    assert note is not None
    return note


@pytest.mark.parametrize("has_reload", [True, False])
def test_update_started_message_names_reload_only_where_the_frontend_has_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, has_reload: bool
) -> None:
    copy = new_frontend(monkeypatch)
    _session(monkeypatch, copy, tmp_path, f"// Tools: {RELOAD_TOOL}" * has_reload)

    message = reinstall._auto_update_started()

    assert (RELOAD_TOOL in message) is has_reload
    assert (NEW_SESSION in message.lower()) is not has_reload


@pytest.mark.parametrize("has_reload", [True, False])
def test_update_ended_note_names_reload_only_where_the_frontend_has_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, has_reload: bool
) -> None:
    copy = new_frontend(monkeypatch)
    _session(monkeypatch, copy, tmp_path, f"// Tools: {RELOAD_TOOL}" * has_reload)

    note = _update_ended_note(monkeypatch, tmp_path)

    assert (RELOAD_TOOL in note) is has_reload
    assert (NEW_SESSION in note.lower()) is not has_reload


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
    assert HeadlessBlock().startup_blocks([])


def test_another_frontends_headless_var_does_not_make_a_session_headless(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    _session(monkeypatch, copy, tmp_path)
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "sdk-cli")

    assert not _is_headless()
    assert HeadlessBlock().startup_blocks([]) == []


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


def _skill_edit(tmp_path: Path) -> HookResult | None:
    core = tmp_path / "core" / "src" / "llm_prompts" / "prompts"
    overlay = tmp_path / "overlay-src" / "src" / "acme_prompts" / "prompts"
    owned = overlay / "shared" / "skills" / "chat-watch" / "SKILL.md"
    owned.parent.mkdir(parents=True)
    owned.write_text("# w\n", encoding="utf-8")
    core.mkdir(parents=True)
    edited = (
        tmp_path
        / "wt"
        / "src"
        / "llm_prompts"
        / "prompts"
        / "shared"
        / "skills"
        / "chat-watch"
        / "SKILL.md"
    )
    return skill_owner_block(edited, [core, overlay])


def test_skill_owner_block_says_to_fork_with_target_where_the_frontend_can(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch)
    _session(monkeypatch, copy, tmp_path, "// Tools: fork (params: target)")

    result = _skill_edit(tmp_path)

    assert result is not None
    assert result.block is not None
    assert "fork with target set to" in result.block


def test_skill_owner_block_says_to_work_in_that_checkout_where_it_cannot_fork(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch)
    _session(monkeypatch, copy, tmp_path, "// Tools: fork (params: branch)")

    result = _skill_edit(tmp_path)

    assert result is not None
    assert result.block is not None
    assert "target" not in result.block
    assert "session in that checkout" in result.block
