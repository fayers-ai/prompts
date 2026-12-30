"""Each push and gh write gate denies the agent's call through the hook binary."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from support.git_repo import git
from support.hooks.agent_call import assert_blocked, shell_call, use_fresh_home

if TYPE_CHECKING:
    from pathlib import Path
    import subprocess

pytestmark = [pytest.mark.real_io, pytest.mark.usefixtures("session")]


def assert_allowed(run: subprocess.CompletedProcess[str]) -> None:
    """Fail unless the run passed with no message."""
    assert (run.returncode, run.stderr) == (0, ""), run


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the hook a fresh home."""
    use_fresh_home(tmp_path, monkeypatch)


@pytest.fixture
def config(tmp_path: Path) -> Path:
    """Return the llm-prompts config dir the hook reads."""
    path = tmp_path / "config" / "llm-prompts"
    path.mkdir(parents=True)
    return path


@pytest.fixture
def branch(tmp_path: Path) -> Path:
    """Return a repo on a branch with one commit beyond `origin/HEAD`."""
    path = tmp_path / "repo"
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    git(path, "remote", "add", "origin", "git@github.com:someone/project.git")
    (path / "a.txt").write_text("a\n")
    git(path, "add", "-A")
    git(path, "commit", "-qm", "base")
    git(path, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(path, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    git(path, "checkout", "-qb", "feature")
    (path / "a.txt").write_text("b\n")
    git(path, "commit", "-qam", "change")
    return path


def test_push_with_a_listed_name_is_blocked(branch: Path, config: Path) -> None:
    (config / "internal-names.txt").write_text("acme-tool\n")
    (branch / "a.txt").write_text("uses Acme-Tool here\n")
    git(branch, "commit", "-qam", "name")
    run = shell_call("git push origin HEAD:feature", branch, real_process=True)
    assert_blocked(run, "`acme-tool`")


def test_push_without_a_listed_name_is_allowed(branch: Path, config: Path) -> None:
    (config / "internal-names.txt").write_text("acme-tool\n")
    run = shell_call("git push origin HEAD:feature", branch, real_process=True)
    assert_allowed(run)


def test_push_of_head_is_blocked_only_mid_rebase(branch: Path) -> None:
    marker = branch / ".git" / "rebase-merge"
    marker.mkdir()
    assert_blocked(shell_call("git push origin HEAD:feature", branch), "in progress")
    marker.rmdir()
    assert_allowed(shell_call("git push origin HEAD:feature", branch))


def test_push_that_empties_a_remote_branch_is_blocked_once(branch: Path) -> None:
    git(branch, "update-ref", "refs/remotes/origin/feature", "HEAD")
    assert_allowed(shell_call("git push origin feature", branch))
    emptying = "git push --force origin main:feature"
    assert_blocked(shell_call(emptying, branch), "holds no commits beyond")
    assert_allowed(shell_call(emptying, branch))


def test_pr_body_with_a_listed_name_is_blocked(tmp_path: Path, config: Path) -> None:
    (config / "internal-names.txt").write_text("acme-process\n")
    (tmp_path / "body.md").write_text("Run Acme-Process first.\n")
    run = shell_call("gh pr comment 1 --body-file body.md", tmp_path, real_process=True)
    assert_blocked(run, "`acme-process`")


def _issue_naming_notes(tmp_path: Path, config: Path, delimiter: str) -> str:
    """Write a file holding a listed name, and return an issue command naming it."""
    (config / "internal-names.txt").write_text("acme-process\n")
    (tmp_path / "notes.md").write_text("see acme-process\n")
    return (
        f"gh issue create --repo a/b --title t --body-file - <<{delimiter}\n"
        "Fix `notes.md` now.\nEOF\n"
    )


def test_expanding_heredoc_block_names_the_file(tmp_path: Path, config: Path) -> None:
    run = shell_call(
        _issue_naming_notes(tmp_path, config, "EOF"), tmp_path, real_process=True
    )
    assert_blocked(run, "notes.md`, whose text contains `acme-process`")


def test_quoted_heredoc_mentioning_a_file_is_allowed(
    tmp_path: Path, config: Path
) -> None:
    run = shell_call(
        _issue_naming_notes(tmp_path, config, "'EOF'"), tmp_path, real_process=True
    )
    assert (run.returncode, run.stderr) == (0, ""), run
