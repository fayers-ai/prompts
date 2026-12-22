"""The delegate wording of the lead's guards follows the session frontend's tools."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, cast

from cline_hooks.core.frontend import FRONTEND_ENV_KEY
from cline_hooks.core.vocabulary import CanonicalHook, CanonicalTool, PluginScope
from fai_core import FrontendCapability, ToolRole
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend
from support.frontends.features_stub import features_stub

from llm_prompts.guards.nudges.nudges import NudgesPlugin
from llm_prompts.guards.nudges.turns import _AGENT_NUDGE_THRESHOLD, increment
from llm_prompts.guards.shell.rules.command_rules import CommandRulesPlugin
from llm_prompts.guards.tools import tool_guards
from llm_prompts.guards.worktree.fork_guard import ForkGuardPlugin

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fai_core import Frontend

LOGGER = logging.getLogger("test")
FORK_CONTEXT = "fork-context"
FORK_WAKE = "fork-wake"
LARGE_FILE_LINES = 1200


def _session(
    monkeypatch: pytest.MonkeyPatch, frontend: type[Frontend], *features: str
) -> None:
    """Make ``frontend`` the session frontend with the fai ``features``."""
    monkeypatch.setenv(FRONTEND_ENV_KEY, frontend.name)
    stub = features_stub(features=features)
    monkeypatch.setattr(
        "llm_prompts.render.core.features.build_features", lambda *_a, **_k: stub
    )


def _fork_guard_note() -> str:
    result = ForkGuardPlugin().on_hook(
        PluginScope.PRE_SHELL,
        logger=LOGGER,
        tool_name=CanonicalTool.SHELL,
        command="pytest tests",
    )
    return "".join(result.notes) if result else ""


def _read_block(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(tool_guards, "_scratch_dir", lambda: tmp_path / "scratch")
    big = tmp_path / "big.txt"
    big.write_text("line\n" * LARGE_FILE_LINES, encoding="utf-8")
    result = tool_guards._read_guard(LOGGER, {"path": str(big)}, in_lead=True)
    assert result is not None
    assert result.block
    return result.block


def _fan_out_nudge(task_id: str) -> str:
    for _ in range(_AGENT_NUDGE_THRESHOLD - 1):
        increment(task_id)
    result = NudgesPlugin().on_hook(
        CanonicalHook.USER_PROMPT_SUBMIT,
        logger=LOGGER,
        task_id=task_id,
        message="carry on",
    )
    notes = result.notes if result else []
    return " ".join(note for note in notes if "FAN-OUT" in note)


@pytest.fixture(
    params=[
        pytest.param(lambda _tmp, _mp: _fork_guard_note(), id="fork-guard"),
        pytest.param(_read_block, id="large-read-block"),
        pytest.param(lambda _tmp, _mp: _fan_out_nudge("delegate-text"), id="nudge"),
    ]
)
def site(request: pytest.FixtureRequest) -> Callable[[Path, pytest.MonkeyPatch], str]:
    """Each guard text that names a delegate, as a function building that text."""
    return cast("Callable[[Path, pytest.MonkeyPatch], str]", request.param)


def test_a_frontend_with_fork_context_is_pointed_to_a_fork(
    site: Callable[[Path, pytest.MonkeyPatch], str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    _session(monkeypatch, copy, FORK_CONTEXT)

    assert "fork" in site(tmp_path, monkeypatch)


def test_a_frontend_with_a_native_spawn_tool_is_pointed_to_that_tool(
    site: Callable[[Path, pytest.MonkeyPatch], str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = new_frontend(monkeypatch, like=ClaudeCode)
    _session(monkeypatch, copy)

    text = site(tmp_path, monkeypatch)

    assert copy.native_tools[ToolRole.SPAWN_AGENT] in text
    assert "fork" not in text


def _without_spawn_tool(monkeypatch: pytest.MonkeyPatch) -> type[Frontend]:
    tools = {
        role: name
        for role, name in Pi.native_tools.items()
        if role is not ToolRole.SPAWN_AGENT
    }
    copy = new_frontend(monkeypatch, like=Pi, native_tools=tools)
    _session(monkeypatch, copy)
    return copy


def test_a_frontend_with_no_way_to_delegate_gets_no_fork_note(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _without_spawn_tool(monkeypatch)

    assert _fork_guard_note() == ""


def test_a_frontend_with_no_way_to_delegate_gets_no_advice_on_a_large_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _without_spawn_tool(monkeypatch)

    block = _read_block(tmp_path, monkeypatch)

    assert "fork" not in block
    assert "subagent" not in block


def test_a_frontend_with_no_way_to_delegate_gets_no_fan_out_nudge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _without_spawn_tool(monkeypatch)

    assert _fan_out_nudge("delegate-text-none") == ""


def _true_rule_message() -> str:
    rules = CommandRulesPlugin().all_rules()
    rule = next(r for r in rules if r.command == "true")
    return rule.message


@pytest.mark.parametrize(
    ("like", "capabilities", "features"),
    [
        (ClaudeCode, ClaudeCode.capabilities, ()),
        (Pi, Pi.capabilities - {FrontendCapability.COMPLETION_WAKES}, (FORK_WAKE,)),
    ],
    ids=["completion-wakes", "fork-wake"],
)
def test_the_true_rule_says_a_notification_resumes_a_frontend_that_wakes(
    monkeypatch: pytest.MonkeyPatch,
    like: type[Frontend],
    capabilities: frozenset[FrontendCapability],
    features: tuple[str, ...],
) -> None:
    copy = new_frontend(monkeypatch, like=like, capabilities=capabilities)
    _session(monkeypatch, copy, *features)

    assert "completion notification" in _true_rule_message()


def test_the_true_rule_names_no_notification_where_nothing_wakes_the_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = new_frontend(
        monkeypatch,
        like=Pi,
        capabilities=Pi.capabilities - {FrontendCapability.COMPLETION_WAKES},
    )
    _session(monkeypatch, copy)

    assert "completion notification" not in _true_rule_message()
