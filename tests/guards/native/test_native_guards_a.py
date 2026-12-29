"""Tests that the checkout lock reads its frontend facts from fai-core."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import TYPE_CHECKING

from cline_hooks.core.frontend import FRONTEND_ENV_KEY
from cline_hooks.core.protocol import set_protocol
from cline_hooks.frontends.pi.protocol import PiProtocol
from fai_core import FrontendCapability
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from support.frontends import new_frontend

from llm_prompts.guards.worktree import checkout_lock

if TYPE_CHECKING:
    import pytest

FRONTEND_NAMES = {"Pi", "PiProtocol", "ClaudeCodeProtocol"}


def _session(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv(FRONTEND_ENV_KEY, name)
    set_protocol(PiProtocol())


def _locked_pid(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, frontend: str
) -> int | None:
    _session(monkeypatch, frontend)
    monkeypatch.setattr(
        checkout_lock, "_git_dir_of", lambda path: str(tmp_path / ".git")
    )
    monkeypatch.setattr(checkout_lock, "agent_pid", lambda: 4242)

    checkout_lock._claim([([str(tmp_path / "a.txt")], False)], "s1", take=True)

    (lock,) = json.loads(checkout_lock._locks_path().read_text())
    pid: int | None = lock["pid"]
    return pid


def test_a_checkout_lock_records_the_agent_pid_where_the_frontend_has_tool_call_guards(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert FrontendCapability.TOOL_CALL_GUARDS in ClaudeCode.capabilities

    assert _locked_pid(monkeypatch, tmp_path, ClaudeCode.name) == 4242


def test_a_checkout_lock_records_no_pid_where_the_frontend_lacks_tool_call_guards(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    frontend = new_frontend(
        monkeypatch,
        like=ClaudeCode,
        capabilities=ClaudeCode.capabilities - {FrontendCapability.TOOL_CALL_GUARDS},
    )

    assert _locked_pid(monkeypatch, tmp_path, frontend.name) is None


def test_the_checkout_lock_imports_no_frontend_protocol_or_definition() -> None:
    imported = {
        alias.name
        for node in ast.walk(
            ast.parse(Path(checkout_lock.__file__).read_text(encoding="utf-8"))
        )
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }

    assert not imported & FRONTEND_NAMES
