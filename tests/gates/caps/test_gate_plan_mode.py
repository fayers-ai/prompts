"""Tests that plan-mode prompt text gates on PLAN_MODE and names tools by role."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from fai_core import FrontendCapability, ToolRole
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend, render_text
from support.frontends.features_stub import features_stub

from llm_prompts.guards.push.submission import prompt_roots
from llm_prompts.render.core.features import build_features

if TYPE_CHECKING:
    from fai_core import Frontend

    from llm_prompts.render.core.features import FaiFeatures

_ROOT = Path(__file__).resolve().parents[3]
_SHARED = _ROOT / "src" / "llm_prompts" / "prompts" / "shared"
_PLAN = "skills/refine-plan/plan.md"
_PLANNING = "rules/planning.md"
_ASK_USER = "rules/ask-user.md"
_ENTER = "plan_enter"
_EXIT = "plan_exit"
_NEUTRAL_STEP = "then present the plan"

pytestmark = pytest.mark.real_prompts


def _render(
    relative: str, frontend: type[Frontend], features: FaiFeatures | None = None
) -> str:
    source = (_SHARED / relative).read_text(encoding="utf-8")
    return render_text(source, frontend, features)


def _flat(text: str) -> str:
    return " ".join(text.split())


def _with_role(
    monkeypatch: pytest.MonkeyPatch,
    like: type[Frontend],
    role: ToolRole,
    tool: str,
    *,
    plan_mode: bool,
) -> type[Frontend]:
    capabilities = set(like.capabilities) - {FrontendCapability.PLAN_MODE}
    if plan_mode:
        capabilities.add(FrontendCapability.PLAN_MODE)
    return new_frontend(
        monkeypatch,
        like,
        capabilities=frozenset(capabilities),
        native_tools={**like.native_tools, role: tool},
    )


def test_a_pi_copy_renders_the_same_text_as_pi(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    features = build_features(Pi, prompt_roots())
    copy = new_frontend(monkeypatch, Pi)
    for relative in (_PLAN, _PLANNING, _ASK_USER):
        text = _render(relative, copy, features)
        text = text.replace(copy.display_name, Pi.display_name)
        text = text.replace(copy.name, Pi.name)
        assert text == _render(relative, Pi, features)


def test_plan_step_names_the_enter_plan_mode_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert FrontendCapability.ROLE_BUNDLES in Pi.capabilities
    copy = _with_role(monkeypatch, Pi, ToolRole.ENTER_PLAN_MODE, _ENTER, plan_mode=True)
    assert f"then `{_ENTER}`" in _flat(_render(_PLAN, copy))


def test_plan_step_is_neutral_without_plan_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    codex = new_frontend(monkeypatch, Codex)
    pi = _with_role(monkeypatch, Pi, ToolRole.ENTER_PLAN_MODE, _ENTER, plan_mode=False)
    for frontend in (codex, pi):
        text = _flat(_render(_PLAN, frontend))
        assert _NEUTRAL_STEP in text
        assert _ENTER not in text


def test_plan_step_is_neutral_without_an_enter_plan_mode_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tools = {
        role: name
        for role, name in ClaudeCode.native_tools.items()
        if role != ToolRole.ENTER_PLAN_MODE
    }
    copy = new_frontend(monkeypatch, ClaudeCode, native_tools=tools)
    assert FrontendCapability.PLAN_MODE in copy.capabilities
    assert _NEUTRAL_STEP in _flat(_render(_PLAN, copy))


def test_plan_approval_names_the_exit_plan_mode_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = _with_role(
        monkeypatch, ClaudeCode, ToolRole.EXIT_PLAN_MODE, _EXIT, plan_mode=True
    )
    assert f"Plan approval goes through `{_EXIT}`" in _render(_ASK_USER, copy)


def test_no_plan_mode_leaves_only_the_tool_permissions_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capabilities = frozenset(ClaudeCode.capabilities) - {FrontendCapability.PLAN_MODE}
    copy = new_frontend(monkeypatch, ClaudeCode, capabilities=capabilities)
    text = _render(_ASK_USER, copy)
    ask = copy.native_tools[ToolRole.ASK_QUESTION]
    assert f"Tool permissions go through the harness prompt, not `{ask}`" in text
    assert "Plan approval goes through" not in text


def test_no_plan_mode_drops_the_session_scope_gate_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = new_frontend(monkeypatch, Codex)
    text = _render(_PLANNING, copy, features_stub(plugin_on=False))
    assert "This gates calling" not in text
