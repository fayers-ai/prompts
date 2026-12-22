"""Tests that the fork text gates on the fai tool, not on ROLE_BUNDLES."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fai_core import FrontendCapability, InstallKind, ToolRole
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
    "skills/eagle-vision/SKILL.md",
    "skills/lead/SKILL.md",
    "skills/refine-plan/SKILL.md",
    "skills/pickup/SKILL.md",
    "rules/planning.md",
    "rules/local-before-remote.md",
    "skills/spawn-prompt/SKILL.md",
    "rules/anti-yap.md",
    "includes/team-member-tail.md",
    "includes/team-start.md",
    "rules/herdr.md",
    "skills/handoff/SKILL.md",
    "rules/delegation.md",
)
_COLD_PER_NODE = "cold-worker `fork` per node"
_FORK_PER_UNIT = "parallel `fork`s, one per unit"


def _without_role_bundles(monkeypatch: pytest.MonkeyPatch) -> type[Frontend]:
    capabilities = Pi.capabilities - {FrontendCapability.ROLE_BUNDLES}
    return new_frontend(monkeypatch, Pi, capabilities=capabilities)


@pytest.mark.real_prompts
def test_frontend_copied_from_pi_renders_the_scope_files_as_pi(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert_copy_renders_as_pi(monkeypatch, _SCOPE)


@pytest.mark.parametrize(
    ("relative", "fork_text"),
    [
        ("skills/eagle-vision/SKILL.md", _COLD_PER_NODE),
        ("rules/local-before-remote.md", _FORK_PER_UNIT),
    ],
)
def test_role_bundles_without_the_fork_tool_drops_the_fork_text(
    relative: str, fork_text: str
) -> None:
    text = render_text(_source(relative), Pi, features_stub())
    assert fork_text not in text
    assert "`coordinator`" not in text


def test_fork_tool_alone_gives_the_fork_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = _without_role_bundles(monkeypatch)
    source = _source("rules/local-before-remote.md")
    assert _FORK_PER_UNIT in render_text(source, frontend, features_stub(["fork"]))


def test_fork_without_the_agent_param_gives_the_subagent_validator() -> None:
    features = features_stub([("fork", ToolRole.SPAWN_AGENT)])
    text = render_text(_source("skills/refine-plan/SKILL.md"), Pi, features)
    assert "subagent via" in text
    assert "cold worker (`fork` with `agent`)" not in text


def test_fork_with_the_agent_param_gives_the_cold_worker_validator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = _without_role_bundles(monkeypatch)
    features = features_stub([("fork", ToolRole.SPAWN_AGENT, ("agent",))])
    text = render_text(_source("skills/refine-plan/SKILL.md"), frontend, features)
    assert "cold worker (`fork` with `agent`)" in text


def test_no_messaging_and_no_fork_tool_renders_no_delegation_fork_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capabilities = Codex.capabilities - {FrontendCapability.AGENT_MESSAGING}
    frontend = new_frontend(monkeypatch, Codex, capabilities=capabilities)
    text = render_text(_source("rules/delegation.md"), frontend, features_stub())
    assert "as a cold worker (`" not in text
    assert "## Reuse a warm fork" not in text


@pytest.mark.real_prompts
@pytest.mark.parametrize(
    ("relative", "teams", "present", "absent"),
    [
        ("skills/lead/SKILL.md", "0", "Each can start its own", "with `branch`"),
        ("skills/eagle-vision/SKILL.md", "0", "`resume: true`", "`fork_resume` the"),
        ("skills/pr-review/review-loop.md", "0", "`fork_resume`", "with `from`"),
        ("rules/delegation.md", "0", "A fork commits", "`coordinator`"),
        ("rules/delegation.md", "1", "units go to `coordinator`", "MUST fork a new"),
        ("rules/local-before-remote.md", "0", _FORK_PER_UNIT, "a `coordinator`"),
        ("rules/local-before-remote.md", "1", "a `coordinator`", _FORK_PER_UNIT),
    ],
)
def test_claude_code_gets_only_text_its_fork_and_teams_support(
    monkeypatch: pytest.MonkeyPatch,
    relative: str,
    teams: str,
    present: str,
    absent: str,
) -> None:
    monkeypatch.setenv(ClaudeCode.task_list_env, teams)
    text = render_text(_source(relative), ClaudeCode)
    assert present in text
    assert absent not in text


@pytest.mark.parametrize(
    ("fact", "value", "unwanted"),
    [
        (
            "capabilities",
            ClaudeCode.capabilities - {FrontendCapability.COMPLETION_WAKES},
            "Completion wakes you",
        ),
        (
            "install_subdirs",
            {
                kind: subdir
                for kind, subdir in ClaudeCode.install_subdirs.items()
                if kind != InstallKind.AGENTS
            },
            "-high`)",
        ),
    ],
)
def test_delegation_drops_text_the_frontend_lacks(
    monkeypatch: pytest.MonkeyPatch,
    fact: str,
    value: object,
    unwanted: str,
) -> None:
    frontend = new_frontend(monkeypatch, ClaudeCode, **{fact: value})
    text = render_text(_source("rules/delegation.md"), frontend, features_stub())
    assert unwanted not in text
