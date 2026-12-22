"""Each guard blocks its call through the pi hook, not only adds a note after it."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from cline_hooks.state.files.disabled_plugins import disable
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.git_repo import git, linked_worktree, staged_repo
from support.hooks.agent_call import assert_blocked, hook_call, pi_call
from support.hooks.fake_gh import path_at_review_limit

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = [pytest.mark.real_io, pytest.mark.usefixtures("pi_session")]


@pytest.fixture
def pi_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the hook a fresh home, with the skill gate off for git calls."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "agent"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")
    disable("SkillGuardPlugin")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Return a primary checkout with one commit and a staged change."""
    return staged_repo(tmp_path)


@pytest.fixture
def worktree(repo: Path, tmp_path: Path) -> Path:
    """Return a linked worktree of the repo on its own branch."""
    return linked_worktree(repo, tmp_path)


@pytest.mark.parametrize(
    ("command", "reason"),
    [
        ("python3 -c 'import json; print(json.load(open(\"a\")))'", "jq"),
        ("set -e $FLAGS", "set -e"),
        ("set -o errexit", "errexit"),
        ("fuser -k 8080/tcp", "PID"),
        ("kill $(lsof -ti:8080)", "PID"),
        ("docker compose down -v", "volume"),
    ],
)
def test_shell_rules_block(command: str, reason: str, tmp_path: Path) -> None:
    assert_blocked(pi_call("bash", {"command": command}, tmp_path), reason)


def test_shell_rules_block_a_stash_in_a_linked_worktree(
    worktree: Path,
) -> None:
    assert_blocked(pi_call("bash", {"command": "git stash"}, worktree), "stash")


def test_artifact_text_blocks_a_banned_word(worktree: Path) -> None:
    command = "git commit -m 'fix the seam'"
    assert_blocked(pi_call("bash", {"command": command}, worktree), "wording rules")


def test_artifact_text_blocks_a_shared_temp_file(tmp_path: Path) -> None:
    command = "gh pr create --body-file /tmp/body.md"
    assert_blocked(pi_call("bash", {"command": command}, tmp_path), "shared temp dir")


def test_commit_guard_blocks_a_push_without_a_test_run(worktree: Path) -> None:
    (worktree / "a.txt").write_text("c\n")
    git(worktree, "commit", "-qam", "change")
    assert_blocked(
        pi_call(
            "bash",
            {"command": "git push"},
            worktree,
            {"PI_CONTEXT_TEST_CMD": "just"},
        ),
        "just",
    )


def test_primary_checkout_guard_blocks_a_commit(repo: Path) -> None:
    payload: dict[str, object] = {
        "hook_event_name": "tool_call",
        "tool_name": "bash",
        "tool_input": {"command": "git commit -m change"},
        "cwd": str(repo),
        "session_id": "s",
        "agent_id": "r1",
    }
    assert_blocked(
        hook_call(payload, {**os.environ, "CLINE_HOOKS_FRONTEND": Pi.name}),
        "worktree",
    )


def test_review_limit_guard_blocks_a_review_at_the_limit(tmp_path: Path) -> None:
    path = path_at_review_limit(tmp_path)
    assert_blocked(
        pi_call(
            "bash",
            {"command": "gh pr create --repo acme/widgets --fill"},
            tmp_path,
            {"PATH": path},
        ),
        "at the limit",
    )


@pytest.fixture
def skill(tmp_path: Path) -> Path:
    """Return a skill file of 100 lines."""
    path = tmp_path / "skills" / "demo" / "SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text("".join(f"line {n}\n" for n in range(1, 101)))
    return path


def test_full_read_guard_gives_the_whole_skill_on_a_partial_read(
    skill: Path, tmp_path: Path
) -> None:
    run = pi_call("read", {"path": str(skill), "offset": 10, "limit": 5}, tmp_path)
    assert run.returncode == 0, run
    assert "line 100" in run.stdout


def test_full_read_guard_runs_a_shell_filter_of_a_skill_with_its_text(
    skill: Path, tmp_path: Path
) -> None:
    run = pi_call("bash", {"command": f"grep x {skill} && true"}, tmp_path)
    assert run.returncode == 0, run
    assert "line 100" in run.stdout
