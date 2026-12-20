"""Tests for the guard that makes a ready PR a draft before a push to its branch."""

from __future__ import annotations

import logging
import re
import subprocess
from typing import TYPE_CHECKING

from cline_hooks.core.plugin import HookResult
import pytest
from support.contribute_patch import set_contribute
from support.git_repo import git

from llm_prompts.common.exit_reason import ExitReason
from llm_prompts.github import unready
from llm_prompts.guards.pr.contribute import ContributeGuard

if TYPE_CHECKING:
    from pathlib import Path

_LOG = logging.getLogger("test")

_FRONTEND = "pi"
_PRS = {"feature": 7, "other": 8, "drafted": 9, "stuck": 10}


def _number_of(_repo: Path, branch: str) -> int:
    if branch not in _PRS:
        raise ExitReason("no_github_token")
    return _PRS[branch]


def _without_prefix(block: str) -> str:
    """Return the block without its first-line step and nothing-ran note."""
    return re.sub(
        r"^Blocked.*?Nothing ran\.(?: No other step ran either: run them again\.)? ",
        "",
        block,
    )


def _drafted(*numbers: int) -> list[str]:
    note = "Before the push, made PR #{} a draft. Ready it again with contribute ready."
    return [note.format(n) for n in numbers]


@pytest.mark.real_io
@pytest.mark.parametrize(
    "case",
    [
        ("git push", _drafted(7), ""),
        ("git push origin stuck", [], "Not pushed: PR #10 stays ready"),
        ("git push origin drafted", [], ""),
        ("git push origin gone", [], "Not pushed: could not check the PR on gone"),
        ("git push --all", _drafted(7, 8), ""),
        ("git push; fai-prompts contribute ready --tier agent 7", [], ""),
        ("git push && gh pr ready 7 --repo fayers-ai/prompts", _drafted(7), "MUST NOT"),
    ],
)
def test_push_makes_a_ready_pr_a_draft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: tuple[str, list[str], str]
) -> None:
    command, notes, block = case
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", _FRONTEND)
    git(tmp_path, "init", "-q", "-b", "feature")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "base")
    git(tmp_path, "branch", "other")
    set_contribute(monkeypatch, "_pr_number_of", _number_of)
    set_contribute(monkeypatch, "_pr_view", lambda _r, n, _f: {"isDraft": n == 9})
    monkeypatch.setattr(unready, "run_unready", lambda _r, n: n == 10)
    kwargs = {"workspace_roots": [str(tmp_path)], "command": command}
    result = (
        ContributeGuard().on_hook("PreShell", logger=_LOG, **kwargs) or HookResult()
    )
    reason = _without_prefix(result.block or "")
    assert (result.notes, reason[: len(block) or 1]) == (notes, block)


@pytest.mark.real_io
def test_failed_pr_check_block_shows_the_first_stderr_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", _FRONTEND)
    git(tmp_path, "init", "-q", "-b", "feature")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "base")

    def _fail(_repo: Path, _branch: str) -> int:
        raise subprocess.CalledProcessError(
            1, ["gh"], stderr="HTTP 401: Bad credentials\nmore detail\n"
        )

    set_contribute(monkeypatch, "_pr_number_of", _fail)
    result = ContributeGuard().on_hook(
        "PreShell",
        logger=_LOG,
        workspace_roots=[str(tmp_path)],
        command="git push",
    )
    assert result is not None
    assert _without_prefix(result.block or "") == (
        "Not pushed: could not check the PR on feature: HTTP 401: Bad credentials"
    )
