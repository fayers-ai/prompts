"""Tests that proxy-gated prompt text follows the capability it depends on."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from fai_core import Frontend, FrontendCapability, ToolRole
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode

from llm_prompts import frontends
from llm_prompts.render.template import substitute_variables

if TYPE_CHECKING:
    import pytest

_ROOT = Path(__file__).resolve().parents[2]
_RULES = _ROOT / "src" / "llm_prompts" / "prompts" / "shared" / "rules"

_NAME = "overlayfront"

_JUDGMENT_AGENT = "a judgment agent"
_OPUS_AGENT = "an Opus agent"


def _overlay_frontend(
    monkeypatch: pytest.MonkeyPatch, *capabilities: FrontendCapability
) -> None:
    """Register an overlay-only frontend that declares just these capabilities."""
    shipped = frontends.load()
    new = type(
        "OverlayFront",
        (Frontend,),
        {
            "name": _NAME,
            "install_paths": ClaudeCode.install_paths,
            "formats": ClaudeCode.formats,
            "display_name": "Overlay Front",
            "rules_label": "AGENTS.md",
            "capabilities": frozenset(capabilities),
            "native_tools": {role: role.value for role in ToolRole},
        },
    )
    monkeypatch.setattr(frontends, "load", lambda: {**shipped, _NAME: new})


def _render(rule: str) -> str:
    return substitute_variables((_RULES / rule).read_text(), {"AGENT": _NAME})


def test_capability_without_role_bundles_renders_the_capability_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _overlay_frontend(monkeypatch, FrontendCapability.CROSS_PROVIDER_DELEGATES)

    text = _render("delegation.md")

    assert _JUDGMENT_AGENT in text
    assert _OPUS_AGENT not in text


def test_role_bundles_without_the_capability_omits_the_capability_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _overlay_frontend(monkeypatch, FrontendCapability.ROLE_BUNDLES)

    text = _render("delegation.md")

    assert _OPUS_AGENT in text
    assert _JUDGMENT_AGENT not in text
