"""Tests for the guard that sends registered repos' PR calls to `contribute`."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import pytest
from support.git_repo import git

from llm_prompts.guards.pr.contribute import ContributeGuard

if TYPE_CHECKING:
    from pathlib import Path

    from cline_hooks.core.plugin import HookResult


def _guard(command: str) -> HookResult | None:
    return ContributeGuard().on_hook(
        "PreShell",
        logger=logging.getLogger("test"),
        command=command,
        workspace_roots=["/work"],
    )


@pytest.fixture
def pi_frontend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")


pytestmark = pytest.mark.usefixtures("pi_frontend")


@pytest.mark.parametrize(
    ("command", "use"),
    [
        (
            "gh pr create --fill --repo fayers-ai/prompts",
            "contribute open --repo fayers-ai/prompts",
        ),
        ("gh pr create -R fayers-ai/ci --fill", "contribute open --repo fayers-ai/ci"),
        (
            "gh pr ready 3 -R fayers-ai/hooks",
            "contribute ready --repo fayers-ai/hooks --tier <tier>",
        ),
        (
            "gh pr ready 4 -R fayers-ai/.github",
            "contribute ready --repo fayers-ai/.github --tier <tier>",
        ),
        (
            "gh pr merge 3 --auto --squash -R fayers-ai/memory",
            "contribute ready --repo fayers-ai/memory",
        ),
        (
            "gh api -X POST repos/fayers-ai/ci/pulls -f title=x",
            "contribute open --repo fayers-ai/ci",
        ),
        (
            "gh api repos/fayers-ai/prompts/pulls -f title=x",
            "contribute open --repo fayers-ai/prompts",
        ),
        (
            "gh api -X PATCH repos/fayers-ai/ci/pulls/7 -F draft=false",
            "contribute ready --repo fayers-ai/ci --tier <tier>",
        ),
        (
            "gh api repos/fayers-ai/prompts/pulls/7 --method PATCH -f draft=false",
            "contribute ready --repo fayers-ai/prompts --tier <tier>",
        ),
    ],
)
def test_blocks_gh_in_a_registered_repo(command: str, use: str) -> None:
    result = _guard(command)
    assert result is not None
    assert f"`llm-prompts {use}" in (result.block or "")


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create --fill --repo other/app",
        "gh pr create --fill --repo other/prompts",
        "gh pr merge 3 --squash -R fayers-ai/prompts",
        "gh pr view 3 -R fayers-ai/prompts",
        "gh pr ready 3 --undo -R fayers-ai/prompts",
        "gh api repos/fayers-ai/ci/pulls",
        "gh api -X GET repos/fayers-ai/ci/pulls -f state=open",
        "gh api -X PATCH repos/fayers-ai/ci/pulls/7 -F draft=true",
        "gh api -X PATCH repos/fayers-ai/ci/pulls/7 -f title=x",
        "llm-prompts contribute open --repo fayers-ai/ci",
    ],
)
def test_allows_other_commands(command: str) -> None:
    assert _guard(command) is None


def test_pi_ready_command_template_matches_the_block() -> None:
    from llm_prompts.pi.fork_limits import contribute_setting

    result = _guard("gh pr ready 3 -R fayers-ai/hooks")
    command = str(contribute_setting()["ready"]).format(
        repo="fayers-ai/hooks", number="<number>"
    )

    assert result
    assert result.block
    assert f"`{command}`" in result.block


def _delegate_guard(command: str) -> HookResult | None:
    return ContributeGuard().on_hook(
        "PreShell",
        logger=logging.getLogger("test"),
        command=command,
        workspace_roots=["/work"],
        agent_id="delegate-1",
    )


@pytest.mark.parametrize(
    "command",
    [
        "llm-prompts contribute sync --apply",
        "cd /work && llm-prompts contribute sync --tool pi --apply",
    ],
)
def test_delegate_sync_apply_blocked(command: str) -> None:
    result = _delegate_guard(command)
    assert result is not None
    assert "merged branches and worktrees" in (result.block or "")


@pytest.mark.parametrize(
    "command",
    ["llm-prompts contribute sync", "llm-prompts contribute update --apply"],
)
def test_delegate_dry_run_allowed(command: str) -> None:
    assert _delegate_guard(command) is None


def test_main_session_sync_apply_allowed() -> None:
    assert _guard("llm-prompts contribute sync --apply") is None


def test_child_env_sync_apply_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PI_CONTEXT_CHILD", "1")
    assert _guard("llm-prompts contribute sync --apply") is not None


@pytest.mark.real_io
@pytest.mark.parametrize(
    "command", ["gh pr ready 3", "gh pr merge 3 --auto --squash", "gh pr ready"]
)
def test_blocks_ready_in_a_fork_clone_of_a_registered_repo(
    command: str, tmp_path: Path
) -> None:
    git(tmp_path, "init", "-q")
    git(tmp_path, "remote", "add", "origin", "https://github.com/alice/prompts.git")
    result = ContributeGuard().on_hook(
        "PreShell",
        logger=logging.getLogger("test"),
        command=command,
        workspace_roots=[str(tmp_path)],
    )
    assert result
    assert "contribute ready" in (result.block or "")
