"""Tests that guard-enforced and dedicated-tool text gate on their own facts."""

from __future__ import annotations

from pathlib import Path

from fai_core import FrontendCapability, ToolRole
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend, render_text
from support.frontends.features_stub import features_stub

_ROOT = Path(__file__).resolve().parents[3]
_SHARED = _ROOT / "src" / "llm_prompts" / "prompts" / "shared"
_SHELL = "rules/coding-shell.md"
_CONTEXT = "rules/context-window.md"
_RM = "pass `-f` to `rm`"
_GUARDED = (
    "`set -e`",
    "`jq`",
    "kill processes by port",
    "delete a Docker volume",
)
_DEDICATED = "dedicated read/search/edit/write tools"
_NO_EDIT_BY_SHELL = "`sed -i`, a heredoc or a `python3 -` script"
_NO_READ_BY_SHELL = "(`cat`, `grep`, `head`, `tail`)"

pytestmark = pytest.mark.real_prompts


def _source(relative: str) -> str:
    return (_SHARED / relative).read_text(encoding="utf-8")


def _shell_rules(monkeypatch: pytest.MonkeyPatch, *features: str) -> str:
    """Render the shell rules for a Claude Code copy with these fai features."""
    frontend = new_frontend(monkeypatch, ClaudeCode)
    assert FrontendCapability.BACKGROUND_PROCESSES in frontend.capabilities
    return render_text(_source(_SHELL), frontend, features_stub(features=features))


def _context_rules(monkeypatch: pytest.MonkeyPatch, *roles: ToolRole) -> str:
    """Render the context rules for a Pi copy with role bundles and these tools."""
    frontend = new_frontend(
        monkeypatch,
        Pi,
        capabilities=Pi.capabilities | {FrontendCapability.ROLE_BUNDLES},
        native_tools={role: f"native_{role.value}" for role in roles},
    )
    return render_text(_source(_CONTEXT), frontend, features_stub())


def test_shell_rules_without_guards_state_every_guarded_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = _shell_rules(monkeypatch)
    for rule in (*_GUARDED, _RM):
        assert rule in text


def test_shell_rules_with_guards_state_only_the_unguarded_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = _shell_rules(monkeypatch, "guards")
    assert _RM in text
    for rule in _GUARDED:
        assert rule not in text


@pytest.mark.parametrize(
    ("role", "stated", "omitted"),
    [
        (ToolRole.EDIT, _NO_EDIT_BY_SHELL, _NO_READ_BY_SHELL),
        (ToolRole.READ, _NO_READ_BY_SHELL, _NO_EDIT_BY_SHELL),
    ],
)
def test_a_dedicated_tool_forbids_its_shell_substitute(
    monkeypatch: pytest.MonkeyPatch, role: ToolRole, stated: str, omitted: str
) -> None:
    text = _context_rules(monkeypatch, role)
    assert stated in text
    assert omitted not in text


def test_no_read_or_edit_tool_omits_the_dedicated_tool_rules(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = _context_rules(monkeypatch)
    for rule in (_DEDICATED, _NO_EDIT_BY_SHELL, _NO_READ_BY_SHELL):
        assert rule not in text


def test_read_and_edit_tools_state_every_dedicated_tool_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = _context_rules(monkeypatch, ToolRole.READ, ToolRole.EDIT)
    for rule in (_DEDICATED, _NO_EDIT_BY_SHELL, _NO_READ_BY_SHELL):
        assert rule in text
