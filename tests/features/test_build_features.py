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
from llm_prompts.pi.extension_factories import extension_entries
from llm_prompts.render.core.features import build_features
from llm_prompts.render.core.headers import Header, parse_header

CORE_ROOT = Path(__file__).parents[2] / "src" / "llm_prompts" / "prompts"
EXTENSIONS = source_dir(CORE_ROOT, Pi) / "extensions"
MOD_HOOKS = source_dir(CORE_ROOT, ClaudeCode) / "mods" / "fai" / "hooks"


def _set_mods(isolated_config_dir: Path, *, enabled: bool) -> None:
    (isolated_config_dir / "config.toml").write_text(
        f"[mods]\nenabled = {str(enabled).lower()}\n", encoding="utf-8"
    )


def _headers(files: list[Path]) -> dict[Path, Header]:
    return {path: parse_header(path.read_text(encoding="utf-8")) for path in files}


def test_pi_manifest_is_the_headers_of_its_extension_entries() -> None:
    headers = _headers(extension_entries(EXTENSIONS))
    features = build_features(Pi, [CORE_ROOT])

    header_tools = {tool.name for header in headers.values() for tool in header.tools}
    assert header_tools <= set(features["tools"])
    assert set(features["tools"]) - header_tools == {"ask_user"}
    assert set(features["commands"]) == {
        command for header in headers.values() for command in header.commands
    }
    header_features = {
        *(name for header in headers.values() for name in header.features),
        *(f"key:{key}" for header in headers.values() for key in header.keys),
    }
    assert set(features["features"]) == header_features | {"guards", "startup-blocks"}
    assert "key:ctrl+shift+y" in features["features"]
    for entry, header in headers.items():
        suffix = entry.relative_to(EXTENSIONS).as_posix()
        for tool in header.tools:
            assert features["tools"][tool.name]["source"].endswith(suffix)
        for name in header.features:
            assert features["features"][name]["source"].endswith(suffix)


def test_pi_ask_user_package_tool_has_the_ask_question_role() -> None:
    tools = build_features(Pi, [CORE_ROOT])["tools"]

    assert tools["ask_user"]["role"] == ToolRole.ASK_QUESTION.value
    spawners = [
        name
        for name, tool in tools.items()
        if tool.get("role") == ToolRole.SPAWN_AGENT.value
    ]
    assert spawners == ["fork"]


def test_claude_code_manifest_is_the_mod_headers_while_the_plugin_is_on(
    isolated_config_dir: Path,
) -> None:
    _set_mods(isolated_config_dir, enabled=True)
    headers = _headers(sorted(MOD_HOOKS.rglob("*.js")))

    features = build_features(ClaudeCode, [CORE_ROOT])

    assert features["plugin_on"] is True
    assert set(features["tools"]) == {
        tool.name for header in headers.values() for tool in header.tools
    }
    assert set(features["commands"]) == {
        command for header in headers.values() for command in header.commands
    }
    assert "work" in features["tools"]
    assert "/back" in features["commands"]


def test_claude_code_plugin_off_leaves_only_the_guard_features(
    isolated_config_dir: Path,
) -> None:
    _set_mods(isolated_config_dir, enabled=False)

    features = build_features(ClaudeCode, [CORE_ROOT])

    assert features["plugin_on"] is False
    assert features["tools"] == {}
    assert features["commands"] == {}
    assert set(features["features"]) == {"guards", "startup-blocks"}


def test_frontend_with_nothing_shipped_has_an_empty_manifest() -> None:
    features = build_features(Codex, [CORE_ROOT])

    assert features["plugin_on"] is True
    assert features["tools"] == {}
    assert features["commands"] == {}
    assert features["features"] == {}


def test_overlay_entry_replaces_the_core_entry_at_the_same_path(
    tmp_path: Path,
) -> None:
    overlay = source_dir(tmp_path, Pi) / "extensions" / "work.ts"
    overlay.parent.mkdir(parents=True)
    overlay.write_text(
        "// Overlay work.\n// Tools: overlay_work\n// Features: overlay-feature\n",
        encoding="utf-8",
    )

    features = build_features(Pi, [tmp_path, CORE_ROOT])

    assert "overlay_work" in features["tools"]
    assert "overlay-feature" in features["features"]
    assert "work" not in features["tools"]
    assert "work-pr-events" not in features["features"]


def test_features_stub_gives_each_tool_its_role_and_params() -> None:
    stub = features_stub(
        tools=(("ask_user", ToolRole.ASK_QUESTION), ("fork", None, ("agent",)))
    )

    assert stub["tools"]["ask_user"]["role"] == ToolRole.ASK_QUESTION.value
    assert not stub["tools"]["ask_user"].get("params")
    assert not stub["tools"]["fork"].get("role")
    assert stub["tools"]["fork"]["params"] == ["agent"]


def test_render_text_builds_the_features_of_the_frontend_when_none_are_given(
    isolated_config_dir: Path,
) -> None:
    _set_mods(isolated_config_dir, enabled=True)
    source = "{{ FEATURES['tools'] | sort | join(',') }}"

    assert render_text(source, ClaudeCode) == render_text(
        source, ClaudeCode, build_features(ClaudeCode, [CORE_ROOT])
    )
