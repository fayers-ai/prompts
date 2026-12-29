"""Tests for the template globals that read the rendered frontend's fai features."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import render_text
from support.frontends.features_stub import features_stub

from llm_prompts.render.template import substitute_variables

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures("pi_overlay")

_IF = "{{% if {call} %}}yes{{% endif %}}"


def _gate(call: str) -> str:
    return _IF.format(call=call)


@pytest.fixture
def pi_overlay(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Make an overlay that ships a tool, a command and a feature for pi."""
    entry = tmp_path / Pi.name / "extensions" / "entry.ts"
    entry.parent.mkdir(parents=True)
    entry.write_text(
        "// Entry.\n// Tools: fork\n// Commands: /afk\n// Features: afk\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "llm_prompts.install._discover_overlay_paths", lambda **_: [tmp_path]
    )


def test_gates_read_what_the_stub_lists() -> None:
    features = features_stub(["fork"], ["/afk"], ["afk"])
    assert render_text(_gate('has_fai_tool("fork")'), Pi, features) == "yes"
    assert render_text(_gate('has_fai_command("/afk")'), Pi, features) == "yes"
    assert render_text(_gate('has_fai_feature("afk")'), Pi, features) == "yes"


def test_gates_are_false_for_a_name_only_another_frontend_ships() -> None:
    features = features_stub()
    assert render_text(_gate('has_fai_tool("fork")'), Codex, features) == ""
    assert render_text(_gate('has_fai_command("/afk")'), Codex, features) == ""
    assert render_text(_gate('has_fai_feature("afk")'), Codex, features) == ""


@pytest.mark.parametrize(
    "call",
    [
        'has_fai_tool("no_such_tool")',
        'has_fai_command("/no-such-command")',
        'has_fai_feature("no-such-feature")',
    ],
)
def test_gate_on_a_name_no_frontend_ships_raises(call: str) -> None:
    with pytest.raises(LookupError):
        render_text(_gate(call), Pi, features_stub(["fork"]))


def test_fai_tool_gate_checks_the_param() -> None:
    features = features_stub([("fork", None, ("model",))])
    assert render_text(_gate('has_fai_tool("fork", param="agent")'), Pi, features) == ""
    assert (
        render_text(_gate('has_fai_tool("fork", param="model")'), Pi, features) == "yes"
    )


def test_features_default_to_the_frontends_shipped_features() -> None:
    source = _gate('has_fai_tool("fork")')
    assert substitute_variables(source, {"AGENT": Pi.name}) == "yes"
    assert substitute_variables(source, {"AGENT": Codex.name}) == ""


def test_guards_active_global_is_gone() -> None:
    with pytest.raises(Exception, match="guards_active"):
        render_text("{{ guards_active() }}", Pi, features_stub())


def test_fork_param_is_a_template_global() -> None:
    assert render_text("{{ ForkParam.MODEL.name }}", Pi, features_stub()) == "MODEL"
