"""Tests for the template globals that resolve a tool role to a tool."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fai_core import ToolRole
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend, render_text
from support.frontends.features_stub import features_stub

from llm_prompts.render.core.frontend import frontend_has_tool_role
from llm_prompts.render.template import substitute_variables

if TYPE_CHECKING:
    from fai_core import Frontend

_ROLE = ToolRole.STOP_AGENT
_NAME = "{{ tool_name(ToolRole.STOP_AGENT) }}"
_HAS = "{{ has_tool_role(ToolRole.STOP_AGENT) }}"


def test_native_tool_name_wins_over_a_fai_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = new_frontend(monkeypatch, native_tools={_ROLE: "native_stop"})
    features = features_stub([("fai_stop", _ROLE)])
    assert render_text(_NAME, frontend, features) == "native_stop"


def test_fai_tool_fills_a_role_the_frontend_lacks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = new_frontend(monkeypatch, native_tools={})
    features = features_stub([("fai_stop", _ROLE)])
    assert render_text(_HAS, frontend, features) == "True"
    assert render_text(_NAME, frontend, features) == "fai_stop"


def test_unfilled_role_is_false_and_its_name_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = new_frontend(monkeypatch, native_tools={})
    assert render_text(_HAS, frontend, features_stub()) == "False"
    with pytest.raises(LookupError, match=f"{frontend.name}.*{_ROLE.value}"):
        render_text(_NAME, frontend, features_stub())


@pytest.mark.parametrize("frontend", [Pi, ClaudeCode, Codex], ids=lambda f: f.name)
def test_plain_function_matches_the_template_global(
    frontend: type[Frontend],
) -> None:
    for role in ToolRole:
        source = f"{{{{ has_tool_role(ToolRole.{role.name}) }}}}"
        rendered = substitute_variables(source, {"AGENT": frontend.name})
        assert (rendered == "True") is frontend_has_tool_role(frontend, role)
