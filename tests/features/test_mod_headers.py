"""Tests for the tool, command and feature headers of the fai mod modules."""

from __future__ import annotations

from pathlib import Path

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode

from llm_prompts.render.core.headers import parse_header
from llm_prompts.render.core.mod_headers import find_missing_mod_headers

HOOKS_DIR = (
    Path(__file__).parents[2]
    / "src"
    / "llm_prompts"
    / "prompts"
    / ClaudeCode.name
    / "mods"
    / "fai"
    / "hooks"
)

SUMMARY = "// Demo module.\n"


def _missing(tmp_path: Path, files: dict[str, str]) -> list[str]:
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return find_missing_mod_headers(tmp_path)


def _mentions(missing: list[str], module: str, name: str) -> bool:
    return any(module in line and name in line for line in missing)


def test_shipped_mod_modules_name_every_tool_and_command() -> None:
    assert find_missing_mod_headers(HOOKS_DIR) == []


def test_tool_missing_from_header_is_reported_with_its_module(tmp_path: Path) -> None:
    missing = _missing(
        tmp_path,
        {"demo.js": SUMMARY + "$.tool.register({ name: 'demo' });\n"},
    )

    assert _mentions(missing, "demo.js", "demo")


def test_command_missing_from_header_is_reported_with_its_module(
    tmp_path: Path,
) -> None:
    missing = _missing(
        tmp_path,
        {"demo.js": SUMMARY + "$.command.register({ name: 'demo' });\n"},
    )

    assert _mentions(missing, "demo.js", "/demo")


def test_prompt_submit_command_missing_from_header_is_reported(
    tmp_path: Path,
) -> None:
    missing = _missing(
        tmp_path,
        {"demo.js": SUMMARY + "on('prompt.submit', { command: 'demo' }, () => {});\n"},
    )

    assert _mentions(missing, "demo.js", "/demo")


def test_prompt_submit_without_command_needs_no_header(tmp_path: Path) -> None:
    missing = _missing(
        tmp_path,
        {"demo.js": "on('prompt.submit', () => {});\n"},
    )

    assert missing == []


def test_subfolder_tool_is_not_covered_by_the_index_header(tmp_path: Path) -> None:
    missing = _missing(
        tmp_path,
        {
            "index.js": SUMMARY + "// Tools: demo\n",
            "agents/demo.js": SUMMARY + "$.tool.register({ name: 'demo' });\n",
        },
    )

    assert _mentions(missing, "agents/demo.js", "demo")
    assert not any("index.js" in line for line in missing)


def test_shipped_mod_headers_name_the_expected_features() -> None:
    features = {
        path.relative_to(HOOKS_DIR).as_posix(): set(
            parse_header(path.read_text()).features
        )
        for path in HOOKS_DIR.rglob("*.js")
    }

    assert {path: names for path, names in features.items() if names} == {
        "afk/mode.js": {"afk"},
        "replies/quote.js": {"reply-ids"},
        "compact/compact-now.js": {"compact-note"},
        "telemetry/session-stats.js": {"session-stats"},
    }


def test_only_compact_now_and_fork_tools_have_params_and_no_tool_has_a_role() -> None:
    tools = [
        tool
        for path in HOOKS_DIR.rglob("*.js")
        for tool in parse_header(path.read_text()).tools
    ]

    assert {tool.name: list(tool.params) for tool in tools if tool.params} == {
        "compact_now": ["instructions"],
        "fork": ["branch", "base"],
    }
    assert [tool.role for tool in tools if tool.role is not None] == []
