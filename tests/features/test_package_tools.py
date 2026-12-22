"""Tests for the roles that package-tools.json gives third-party pi package tools."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from fai_core import ToolRole
from fai_core.definitions.ai.frontends.pi import Pi

from llm_prompts.frontends import source_dir
from llm_prompts.render.core.features import build_features

if TYPE_CHECKING:
    from collections.abc import Mapping

CORE_ROOT = Path(__file__).parents[2] / "src" / "llm_prompts" / "prompts"


def _package_root(
    root: Path, settings: Mapping[str, object], package_tools: Mapping[str, object]
) -> None:
    folder = source_dir(root, Pi)
    folder.mkdir(parents=True)
    (folder / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    (folder / "package-tools.json").write_text(
        json.dumps(package_tools), encoding="utf-8"
    )


def test_pi_ask_user_package_gives_ask_user_the_ask_question_role_and_its_source() -> (
    None
):
    tool = build_features(Pi, [CORE_ROOT])["tools"]["ask_user"]

    assert tool["role"] == ToolRole.ASK_QUESTION.value
    assert "pi-ask-user" in tool["source"]


def test_package_tool_is_listed_only_while_pi_settings_list_its_package(
    tmp_path: Path,
) -> None:
    package_tools = {
        "pi-demo": {"demo_ask": {"role": ToolRole.ASK_QUESTION.value, "params": ["q"]}}
    }
    listed = tmp_path / "listed"
    unlisted = tmp_path / "unlisted"
    _package_root(listed, {"packages": ["npm:pi-demo@1.0.0"]}, package_tools)
    _package_root(unlisted, {"packages": []}, package_tools)

    tool = build_features(Pi, [listed])["tools"]["demo_ask"]

    assert tool["role"] == ToolRole.ASK_QUESTION.value
    assert tool["params"] == ["q"]
    assert "demo_ask" not in build_features(Pi, [unlisted])["tools"]
