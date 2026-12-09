"""Each guard blocks its call through the pi hook, not only adds a note after it."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

from cline_hooks.state.files.disabled_plugins import disable
import pytest
from support.git_repo import git

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = [pytest.mark.real_io, pytest.mark.usefixtures("pi_session")]

FAKE_GH = """\
#!{python}
import sys
args = " ".join(sys.argv[1:])
pulls = "\\n".join(["me"] * 50) if "pulls" in args else ""
print("me" if " user " in f" {{args}} " else pulls)
"""


@pytest.fixture
def pi_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the hook a fresh home, with the skill gate off for git calls."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "agent"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")
    disable("SkillGuardPlugin")


def pi_call(
    tool_name: str,
    tool_input: dict[str, object],
    cwd: Path,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run the hook binary on a pi `tool_call` event, as the pi bridge does."""
    payload = {
        "hook_event_name": "tool_call",
        "tool_name": tool_name,
        "tool_input": tool_input,
        "cwd": str(cwd),
        "session_id": "s",
    }
    return subprocess.run(
        [sys.executable, "-m", "cline_hooks"],
        input=json.dumps(payload) + "\n",
        env={**os.environ, **(env or {})},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def assert_blocked(run: subprocess.CompletedProcess[str], reason: str) -> None:
    """Assert a pi block: exit 2, the reason on stderr and no note on stdout."""
    assert (run.returncode, run.stdout) == (2, ""), run
    assert reason in run.stderr


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Return a primary checkout with one commit and a staged change."""
    path = tmp_path / "repo"
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    git(path, "remote", "add", "origin", ".")
    (path / "a.txt").write_text("a\n")
    git(path, "add", "a.txt")
    git(path, "commit", "-q", "-m", "base")
    (path / "a.txt").write_text("b\n")
    git(path, "add", "a.txt")
    return path


@pytest.fixture
def worktree(repo: Path, tmp_path: Path) -> Path:
    """Return a linked worktree of the repo on its own branch."""
    path = tmp_path / "worktree"
    git(repo, "worktree", "add", "-q", "-b", "work", str(path))
    return path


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
    assert_blocked(
        pi_call(
            "bash",
            {"command": "git commit -m change"},
            repo,
            {"PI_CONTEXT_CHILD": "/fork/handshake.json"},
        ),
        "worktree",
    )


def test_review_limit_guard_blocks_a_review_at_the_limit(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable))
    gh.chmod(0o755)
    assert_blocked(
        pi_call(
            "bash",
            {"command": "gh pr create --repo acme/widgets --fill"},
            tmp_path,
            {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"},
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


def test_full_read_guard_blocks_a_partial_read_of_a_skill(
    skill: Path, tmp_path: Path
) -> None:
    assert_blocked(
        pi_call("read", {"path": str(skill), "offset": 10, "limit": 5}, tmp_path),
        "in full",
    )


def test_full_read_guard_runs_a_shell_filter_of_a_skill_with_its_text(
    skill: Path, tmp_path: Path
) -> None:
    run = pi_call("bash", {"command": f"grep x {skill} && true"}, tmp_path)
    assert run.returncode == 0, run
    assert "line 100" in run.stdout
