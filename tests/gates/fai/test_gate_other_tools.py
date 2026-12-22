"""Tests that the reload, directory and checkpoint text gates on those fai tools."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fai_core import FrontendCapability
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

    from fai_core import Frontend

_SCOPE = (
    "rules/000-rule-sources.md",
    "rules/maintenance-mode.md",
    "skills/handoff/SKILL.md",
    "rules/planning.md",
    "rules/context-window.md",
)


def _without_role_bundles(monkeypatch: pytest.MonkeyPatch) -> type[Frontend]:
    capabilities = Pi.capabilities - {FrontendCapability.ROLE_BUNDLES}
    return new_frontend(monkeypatch, Pi, capabilities=capabilities)


def _enable_maintenance(config_dir: Path) -> None:
    (config_dir / "config.toml").write_text(
        "[maintenance]\nenabled = true\n", encoding="utf-8"
    )


@pytest.mark.real_prompts
def test_frontend_copied_from_pi_renders_the_scope_files_as_pi(
    monkeypatch: pytest.MonkeyPatch, isolated_config_dir: Path
) -> None:
    _enable_maintenance(isolated_config_dir)
    assert_copy_renders_as_pi(monkeypatch, _SCOPE)


def test_role_bundles_without_reload_tool_omits_the_reload_call() -> None:
    text = render_text(_source("rules/000-rule-sources.md"), Pi, features_stub())
    assert "MUST call `reload_now`" not in text


def test_reload_tool_without_role_bundles_asks_for_the_reload_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = render_text(
        _source("rules/000-rule-sources.md"),
        _without_role_bundles(monkeypatch),
        features_stub(["reload_now"]),
    )
    assert "MUST call `reload_now`" in text


def test_handoff_without_change_dir_tool_omits_the_change_dir_line() -> None:
    text = render_text(
        _source("skills/handoff/SKILL.md"), Pi, features_stub(["compact_now"])
    )
    assert "MUST use `change_dir`" not in text


def test_context_window_without_checkpoint_tool_omits_the_rewind_section() -> None:
    text = render_text(
        _source("rules/context-window.md"), Pi, features_stub(["compact_now"])
    )
    assert "## Checkpoint rewind" not in text


def test_checkpoint_tool_without_role_bundles_rewinds_before_compacting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = render_text(
        _source("rules/planning.md"),
        _without_role_bundles(monkeypatch),
        features_stub(["compact_now", "checkpoint"]),
    )
    assert "MUST `checkpoint rewind` finished detours" in text
