"""Tests that the work text gates on the work tool, the task list and PR-event wakes."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fai_core import FrontendCapability, ToolRole
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend, render_text
from support.frontends.features_stub import features_stub
from support.frontends.pi_copy import (
    assert_copy_renders_as_pi,
    shared_source as _source,
)

if TYPE_CHECKING:
    from fai_core import Frontend

_SCOPE = (
    "skills/todos/work-cap.md",
    "skills/todos/side-requests.md",
    "skills/lead/SKILL.md",
    "skills/lead/watch.md",
    "rules/maintenance-mode.md",
    "skills/llm-prompts/contribute.md",
)
_PR_EVENTS = "work-pr-events"


def _without_role_bundles(
    monkeypatch: pytest.MonkeyPatch, like: type[Frontend] = Pi
) -> type[Frontend]:
    capabilities = like.capabilities - {FrontendCapability.ROLE_BUNDLES}
    return new_frontend(monkeypatch, like, capabilities=capabilities)


@pytest.mark.real_prompts
def test_frontend_copied_from_pi_renders_the_work_text_as_pi(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert_copy_renders_as_pi(monkeypatch, _SCOPE)


def test_work_tool_alone_makes_work_cap_use_work_add(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = _without_role_bundles(monkeypatch)
    text = render_text(
        _source("skills/todos/work-cap.md"), frontend, features_stub(["work"])
    )
    assert "`work add` one ask each before starting" in text


def test_task_list_without_work_tool_makes_work_cap_use_the_create_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = new_frontend(
        monkeypatch,
        Codex,
        capabilities=Codex.capabilities | {FrontendCapability.TASK_LIST},
        native_tools={ToolRole.TASK_CREATE: "NewTask"},
    )
    text = render_text(_source("skills/todos/work-cap.md"), frontend, features_stub())
    assert "MUST `NewTask` one entry each before starting" in text


def test_no_task_list_and_no_work_tool_makes_work_cap_use_memory_tasks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = new_frontend(
        monkeypatch,
        Codex,
        capabilities=Codex.capabilities - {FrontendCapability.TASK_LIST},
        native_tools={
            role: name
            for role, name in Codex.native_tools.items()
            if role is not ToolRole.TASK_CREATE
        },
    )
    text = render_text(_source("skills/todos/work-cap.md"), frontend, features_stub())
    assert "MUST create one memory `task/` entity each before starting" in text


def test_work_tool_without_pr_events_leaves_linked_prs_to_a_watch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = _without_role_bundles(monkeypatch)
    text = render_text(
        _source("skills/lead/watch.md"), frontend, features_stub(["work"])
    )
    assert "A PR linked to a work ask needs no watch" not in text


def test_pr_events_feature_makes_lead_skip_the_watch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = _without_role_bundles(monkeypatch)
    text = render_text(
        _source("skills/lead/SKILL.md"),
        frontend,
        features_stub(["work"], features=[_PR_EVENTS]),
    )
    assert "MUST NOT start a watch, even where another skill says to watch CI" in text


@pytest.mark.real_prompts
def test_claude_code_contribute_text_keeps_the_gh_pr_watch_line() -> None:
    text = render_text(_source("skills/llm-prompts/contribute.md"), ClaudeCode)
    assert "`watch gh-pr` MUST add `--until comments`" in text
