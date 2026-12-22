"""Tests for the wire names of the tools in the fai features."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest

from llm_prompts.render.core.features import build_features

if TYPE_CHECKING:
    from fai_core import Frontend

CORE_ROOT = Path(__file__).parents[2] / "src" / "llm_prompts" / "prompts"


@pytest.mark.parametrize(
    ("frontend", "wire"), [(ClaudeCode, "mcp__fai__fork"), (Pi, "fork")]
)
def test_a_tool_has_the_wire_name_its_frontend_calls_it(
    isolated_config_dir: Path, frontend: type[Frontend], wire: str
) -> None:
    (isolated_config_dir / "config.toml").write_text(
        "[mods]\nenabled = true\n", encoding="utf-8"
    )

    features = build_features(frontend, [CORE_ROOT])

    assert features["tools"]["fork"]["wire"] == wire
