"""Tests for the fai-features manifest built from the shipped sources."""

from __future__ import annotations

from pathlib import Path

from fai_core import ToolRole
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.pi import Pi
from support.frontends import render_text
from support.frontends.features_stub import features_stub

from llm_prompts.frontends import source_dir
from llm_prompts.render.core.features import build_features

CORE_ROOT = Path(__file__).parents[2] / "src" / "llm_prompts" / "prompts"


def _entry(root: Path, header: str) -> None:
    entry = source_dir(root, Pi) / "extensions" / "demo.ts"
    entry.parent.mkdir(parents=True)
    entry.write_text(f"// Demo.\n{header}\n", encoding="utf-8")


def test_manifest_is_the_items_of_the_entry_file_headers(tmp_path: Path) -> None:
    role = ToolRole.SPAWN_AGENT.value
    _entry(
        tmp_path,
        f"// Tools: demo_fork (params: agent, model) (role: {role}), demo_list\n"
        "// Commands: /demo\n// Features: demo-feature\n// Keys: ctrl+x",
    )
    source = "pi/extensions/demo.ts"

    assert build_features(Pi, [tmp_path]) == {
        "tools": {
            "demo_fork": {"source": source, "params": ["agent", "model"], "role": role},
            "demo_list": {"source": source, "params": []},
        },
        "commands": {"/demo": {"source": source}},
        "features": {
            "demo-feature": {"source": source},
            "key:ctrl+x": {"source": source},
            "guards": {"source": "llm_prompts/guards"},
            "startup-blocks": {
                "source": "llm_prompts/guards/session/startup_blocks.py"
            },
        },
    }


def test_frontend_with_nothing_shipped_has_an_empty_manifest() -> None:
    features = build_features(Codex, [CORE_ROOT])

    assert features["tools"] == {}
    assert features["commands"] == {}
    assert features["features"] == {}


def test_overlay_entry_replaces_the_core_entry_at_the_same_path(
    tmp_path: Path,
) -> None:
    overlay, core = tmp_path / "overlay", tmp_path / "core"
    _entry(overlay, "// Tools: overlay_tool\n// Features: overlay-feature")
    _entry(core, "// Tools: core_tool\n// Features: core-feature")

    features = build_features(Pi, [overlay, core])

    assert set(features["tools"]) == {"overlay_tool"}
    assert "overlay-feature" in features["features"]
    assert "core-feature" not in features["features"]


def test_features_stub_gives_each_tool_its_role_and_params() -> None:
    stub = features_stub(
        tools=(("ask_user", ToolRole.ASK_QUESTION), ("fork", None, ("agent",)))
    )

    assert stub["tools"]["ask_user"]["role"] == ToolRole.ASK_QUESTION.value
    assert not stub["tools"]["ask_user"].get("params")
    assert not stub["tools"]["fork"].get("role")
    assert stub["tools"]["fork"]["params"] == ["agent"]


def test_render_text_builds_the_features_of_the_frontend_when_none_are_given() -> None:
    source = "{{ FEATURES['features'] | sort | join(',') }}"

    assert render_text(source, ClaudeCode) == render_text(
        source, ClaudeCode, build_features(ClaudeCode, [CORE_ROOT])
    )
