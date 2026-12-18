from __future__ import annotations

import logging
from pathlib import Path

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest

from llm_prompts.guards.managed_scope import ManagedScopeGuard

LOGGER = logging.getLogger("test")
pytestmark = pytest.mark.usefixtures("pi_frontend")
CORE = "src/llm_prompts/prompts/shared/rules/x.md"


@pytest.fixture
def pi_frontend(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn the guards on and list one overlay-less set of shipped tools."""
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", Pi.name)
    monkeypatch.setattr(
        "llm_prompts.guards.managed_scope.shipped", lambda: ["mcp-memory", "pi-notify"]
    )
    monkeypatch.setattr(
        "llm_prompts.guards.managed_scope.configured_list", lambda _name: []
    )


def blocked(text: str, path: str = CORE, tool: str = "write_to_file") -> str:
    """Return the block message for a write of ``text``, else an empty string."""
    result = ManagedScopeGuard().on_hook(
        "PreToolUse",
        logger=LOGGER,
        tool_name=tool,
        parameters={"path": path, "diff": f"=======\n{text}\n+++++++ REPLACE"},
        workspace_roots=[str(Path.cwd())],
    )
    return (result.block or "") if result else ""


def test_blocks_a_server_that_is_not_shipped() -> None:
    assert "posthog" in blocked("Use `mcp__posthog__exec` first.")


def test_blocks_an_unshipped_npm_package() -> None:
    assert "pi-other" in blocked("packages: npm:pi-other@1.0.0")


def test_allows_a_shipped_server_and_package() -> None:
    assert not blocked("`mcp__memory__search_nodes` and npm:pi-notify@1.5.0")


def test_allows_a_server_listed_under_scope_managed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "llm_prompts.guards.managed_scope.configured_list", lambda _name: ["posthog"]
    )
    assert not blocked("Use `mcp__posthog__exec` first.")


def test_ignores_a_write_outside_the_core_prompts() -> None:
    assert not blocked("mcp__posthog__exec", path="docs/x.md")


def test_blocks_an_edit_too() -> None:
    assert blocked("mcp__posthog__exec", tool="replace_in_file")


def test_allows_a_claude_code_mod_plugin_without_scope_managed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from llm_prompts import install
    from llm_prompts.render.shipped import shipped

    plugin = tmp_path / ClaudeCode.name / "mods" / "fai" / ".claude-plugin"
    plugin.mkdir(parents=True)
    (plugin / "plugin.json").write_text('{"name": "fai"}', encoding="utf-8")
    monkeypatch.setattr(install, "prompts_dir", lambda _module: tmp_path)
    monkeypatch.setattr("llm_prompts.guards.managed_scope.shipped", shipped)
    path = "src/llm_prompts/prompts/claude-code/mods/fai/hooks/x.js"
    assert not blocked("Call `mcp__fai__work` next.", path)
