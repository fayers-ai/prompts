"""Each guard blocks a Claude Code call through the hook, not only adds a note."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

from cline_hooks.state.files.disabled_plugins import disable
import pytest
from support.git_repo import git

import llm_prompts

pytestmark = [pytest.mark.real_io, pytest.mark.usefixtures("claude_session")]

RULES = Path(llm_prompts.__file__).parent / "prompts" / "shared" / "rules"
FAKE_GH = """\
#!{python}
import sys
args = " ".join(sys.argv[1:])
pulls = "\\n".join(["me"] * 50) if "pulls" in args else ""
print("me" if " user " in f" {{args}} " else pulls)
"""


@pytest.fixture
def claude_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the hook a fresh home, with the skill gate off for git calls."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "claude-code")
    disable("SkillGuardPlugin")


def claude_call(
    tool_name: str,
    tool_input: dict[str, object],
    cwd: Path,
    env: dict[str, str] | None = None,
    **fields: object,
) -> subprocess.CompletedProcess[str]:
    """Run the hook binary on a Claude Code `PreToolUse` event."""
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": tool_name,
        "tool_input": tool_input,
        "cwd": str(cwd),
        "session_id": "s",
        "transcript_path": str(cwd / "transcript.jsonl"),
        **fields,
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


def assert_blocked(run: subprocess.CompletedProcess[str], *reasons: str) -> None:
    """Assert a Claude Code block: exit 2 with each reason on stderr."""
    assert run.returncode == 2, run
    for reason in reasons:
        assert reason in run.stderr, run.stderr


def bash(command: str, cwd: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """Run the hook on a Claude Code Bash call."""
    return claude_call("Bash", {"command": command}, cwd, env)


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
        ("kill $(lsof -ti:8080)", "PID"),
        ("docker compose down -v", "volume"),
    ],
)
def test_shell_rules_block(command: str, reason: str, tmp_path: Path) -> None:
    assert_blocked(bash(command, tmp_path), reason)


def test_shell_rules_block_a_stash_in_a_linked_worktree(worktree: Path) -> None:
    assert_blocked(bash("git stash", worktree), "stash")


def test_artifact_text_blocks_a_banned_word(worktree: Path) -> None:
    assert_blocked(bash("git commit -m 'fix the seam'", worktree), "wording rules")


def test_artifact_text_blocks_a_shared_temp_file(tmp_path: Path) -> None:
    command = "gh pr create --body-file /tmp/body.md"
    assert_blocked(bash(command, tmp_path), "shared temp dir")


def test_commit_guard_blocks_a_push_without_a_test_run(worktree: Path) -> None:
    (worktree / "a.txt").write_text("c\n")
    git(worktree, "commit", "-qam", "change")
    assert_blocked(bash("git push", worktree, PI_CONTEXT_TEST_CMD="just"), "just")


def test_primary_checkout_guard_blocks_a_subagent_commit(repo: Path) -> None:
    run = claude_call("Bash", {"command": "git commit -m change"}, repo, agent_id="sub")
    assert_blocked(run, "worktree")


def test_review_limit_guard_blocks_a_review_at_the_limit(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable))
    gh.chmod(0o755)
    path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
    command = "gh pr create --repo acme/widgets --fill"
    assert_blocked(bash(command, tmp_path, PATH=path), "at the limit")


def test_full_read_guard_blocks_a_partial_read_of_a_skill(tmp_path: Path) -> None:
    skill = tmp_path / "skills" / "demo" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("".join(f"line {n}\n" for n in range(1, 3001)))
    run = claude_call(
        "Read", {"file_path": str(skill), "offset": 10, "limit": 5}, tmp_path
    )
    assert_blocked(run, "in full")


def test_size_guard_blocks_a_prompt_source_write() -> None:
    probe = RULES / "999-claude-gate-probe.md"
    body = "The agent finds the seam in the code.\n"
    run = claude_call(
        "Write", {"file_path": str(probe), "content": f"# Probe\n\n{body}"}, RULES
    )
    assert_blocked(run, "prompt-size guard", "prompt_lint")


def test_skill_owner_gate_blocks_a_write_to_another_sources_skill(
    tmp_path: Path,
) -> None:
    skill = tmp_path / "otherpkg/prompts/shared/skills/git-usage/SKILL.md"
    run = claude_call(
        "Write", {"file_path": str(skill), "content": "# git-usage\n"}, tmp_path
    )
    assert_blocked(run, "belongs to the prompt source")
