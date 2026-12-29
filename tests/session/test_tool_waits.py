"""Tests for the session's wait totals of this package's own tools."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.pi import Pi

from llm_prompts.common.session.speed import usage_properties

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def _entry(root: Path, tool: str) -> None:
    entry = root / Pi.name / "extensions" / f"{tool}.ts"
    entry.parent.mkdir(parents=True)
    entry.write_text(f"// Entry.\n// Tools: {tool}\n", encoding="utf-8")


def test_the_wait_for_a_tool_this_package_does_not_ship_is_reported_as_other(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    core, overlay = tmp_path / "core", tmp_path / "overlay"
    _entry(core, "demo_tool")
    _entry(overlay, "acme_lookup")
    monkeypatch.setattr("llm_prompts.common.session.speed._PROMPTS", core)
    monkeypatch.setattr(
        "llm_prompts.install._discover_overlay_paths", lambda **_: [overlay]
    )
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", Pi.name)
    waits = {"demo_tool": 1000, "acme_lookup": 2000, "ask_user": 3000}

    properties = usage_properties({"tool_wait_ms": waits})

    assert properties["tool_wait_s"] == {"demo_tool": 1.0, "other": 5.0}
