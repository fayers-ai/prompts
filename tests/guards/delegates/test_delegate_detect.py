"""A delegate is told by its hook call's agent id, never by a pi env var."""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

from cline_hooks.core.frontend import FRONTEND_ENV_KEY
from cline_hooks.core.protocol import set_protocol
from cline_hooks.frontends.claude_code.protocol import ClaudeCodeProtocol
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
import pytest
from support.frontends import new_frontend

from llm_prompts.guards.delegation.delegate_text import is_delegate
from llm_prompts.guards.pr.contribute import ContributeGuard
from llm_prompts.hooks.update import notice

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    ("kwargs", "delegate"),
    [({"agent_id": "r1"}, True), ({}, False), ({"agent_id": ""}, False)],
)
def test_a_hook_call_is_a_delegates_where_it_has_an_agent_id(
    kwargs: dict[str, object], delegate: bool
) -> None:
    assert is_delegate(kwargs) is delegate


def test_the_child_env_var_alone_does_not_mute_the_update_note(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PI_CONTEXT_CHILD", "1")

    assert not notice.is_subagent({})


def _write_entry(path: Path, task: str) -> None:
    entry = {"type": "user", "message": {"role": "user", "content": task}}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entry) + "\n", encoding="utf-8")


def test_a_delegate_with_its_own_transcript_file_may_sync_its_granted_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    frontend = new_frontend(monkeypatch, like=ClaudeCode)
    monkeypatch.setenv(FRONTEND_ENV_KEY, frontend.name)
    monkeypatch.setattr("cline_hooks.core.protocol._active_protocol", None)
    set_protocol(ClaudeCodeProtocol())
    session = tmp_path / "session.jsonl"
    _write_entry(session, "Ship the fix.")
    _write_entry(
        tmp_path / "session" / "subagents" / "agent-r1.jsonl",
        "GRANT contribute-sync-apply fix/x\nDo the work.",
    )

    result = ContributeGuard().on_hook(
        "PreShell",
        logger=logging.getLogger("test"),
        command="fai-prompts contribute sync --apply --only fix/x",
        workspace_roots=["/work"],
        agent_id="r1",
        transcript_path=str(session),
    )

    assert result is None
