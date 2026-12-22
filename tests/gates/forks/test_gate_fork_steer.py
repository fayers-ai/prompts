"""Tests that the fork_steer text gates on the fai `fork_steer` tool."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fai_core import FrontendCapability
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend, render_text
from support.frontends.features_stub import features_stub
from support.frontends.pi_copy import (
    assert_copy_renders_as_pi,
    shared_source as _source,
)

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures("maintenance_enabled")
_HANDOFF = "skills/handoff/SKILL.md"
_MAINTENANCE = "rules/maintenance-mode.md"
_SOURCES = (_HANDOFF, _MAINTENANCE)
_HANDOFF_STEER = "MUST `fork_steer` each live background fork"
_MAINTENANCE_STEER = "`fork_steer` an owning fork"


@pytest.fixture(name="maintenance_enabled")
def _maintenance_enabled(isolated_config_dir: Path) -> None:
    (isolated_config_dir / "config.toml").write_text(
        "[maintenance]\nenabled = true\n", encoding="utf-8"
    )


@pytest.mark.real_prompts
def test_frontend_copied_from_pi_renders_pi_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert_copy_renders_as_pi(monkeypatch, _SOURCES)


def test_role_bundles_without_fork_steer_leaves_it_out_of_handoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = new_frontend(
        monkeypatch,
        Pi,
        capabilities=Pi.capabilities | {FrontendCapability.ROLE_BUNDLES},
    )
    text = render_text(_source(_HANDOFF), frontend, features_stub())
    assert _HANDOFF_STEER not in text


def test_fork_steer_without_role_bundles_puts_it_in_handoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = new_frontend(
        monkeypatch,
        Pi,
        capabilities=Pi.capabilities - {FrontendCapability.ROLE_BUNDLES},
    )
    text = render_text(_source(_HANDOFF), frontend, features_stub(tools=["fork_steer"]))
    assert _HANDOFF_STEER in text


def test_role_bundles_without_fork_steer_leaves_it_out_of_maintenance_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = new_frontend(
        monkeypatch,
        Pi,
        capabilities=Pi.capabilities | {FrontendCapability.ROLE_BUNDLES},
    )
    text = render_text(_source(_MAINTENANCE), frontend, features_stub(tools=["work"]))
    assert "`work link` an owning ask" in text
    assert _MAINTENANCE_STEER not in text


@pytest.mark.real_prompts
def test_claude_code_handoff_has_no_fork_steer() -> None:
    assert "fork_steer" not in render_text(_source(_HANDOFF), ClaudeCode)
