"""The guards gate reads the guarded frontends and shell variables from fai-core."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from cline_hooks.core.frontend import FRONTEND_ENV_KEY
from fai_core import FrontendCapability
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
from support.frontends import new_frontend

from llm_prompts import frontends
from llm_prompts.guards.gate import frontend_guarded, guards_active, session_frontend

if TYPE_CHECKING:
    from fai_core import Frontend
    import pytest

ROOT = Path(__file__).resolve().parents[3]


def _clear_session(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(FRONTEND_ENV_KEY, raising=False)
    for name in frontends.names():
        if env := frontends.get(name).shell_env:
            monkeypatch.delenv(env, raising=False)


def _with_shell_env() -> list[type[Frontend]]:
    return [f for f in map(frontends.get, frontends.names()) if f.shell_env]


def test_guards_run_in_a_claude_code_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_session(monkeypatch)
    assert ClaudeCode.shell_env
    monkeypatch.setenv(ClaudeCode.shell_env, "1")

    assert guards_active()


def test_frontend_guarded_is_true_exactly_for_frontends_with_tool_call_guards() -> None:
    for name in frontends.names():
        capabilities = frontends.get(name).capabilities
        expected = FrontendCapability.TOOL_CALL_GUARDS in capabilities
        assert frontend_guarded(name) is expected, name


def test_frontend_guarded_is_false_for_an_unknown_frontend() -> None:
    assert not frontend_guarded("no-such-frontend")


def test_session_frontend_is_the_one_whose_shell_variable_is_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidates = _with_shell_env()
    assert candidates
    for frontend in candidates:
        _clear_session(monkeypatch)
        assert frontend.shell_env
        monkeypatch.setenv(frontend.shell_env, "1")

        assert session_frontend() == frontend.name


def test_no_frontend_variable_means_no_session_and_no_guards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_session(monkeypatch)

    assert session_frontend() == ""
    assert not guards_active()


def test_a_new_guarded_frontend_is_active_by_its_shell_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_session(monkeypatch)
    copy = new_frontend(
        monkeypatch,
        like=Pi,
        capabilities=Pi.capabilities | {FrontendCapability.TOOL_CALL_GUARDS},
        shell_env="ACME_AGENT_SHELL",
    )
    monkeypatch.setenv("ACME_AGENT_SHELL", "1")

    assert session_frontend() == copy.name
    assert guards_active()


def test_a_new_frontend_without_tool_call_guards_runs_no_guards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_session(monkeypatch)
    copy = new_frontend(
        monkeypatch,
        like=Pi,
        capabilities=Pi.capabilities - {FrontendCapability.TOOL_CALL_GUARDS},
    )
    monkeypatch.setenv(FRONTEND_ENV_KEY, copy.name)

    assert not guards_active()


def test_the_name_check_allowlist_has_no_entry_for_the_gate() -> None:
    text = (ROOT / ".github/name-check-allowlist.json").read_text("utf-8")
    allowlist = json.loads(text)

    assert not [key for key in allowlist if "guards/gate.py" in key]
