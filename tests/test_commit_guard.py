"""Tests for the push checks of the commit guard."""

from __future__ import annotations

import logging
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import pytest
from cline_hooks.core.plugin import HookResult

from llm_prompts.guards.commit.pushing import _blocked_once
from llm_prompts.guards.commit_guard import CommitGuard
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = [pytest.mark.real_io, pytest.mark.usefixtures("guards_on")]
LOGGER = logging.getLogger("test")
RunHook = Callable[..., HookResult | None]


@pytest.fixture
def guards_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn the guards on."""
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Return a git repo with one file."""
    path = tmp_path / "repo"
    path.mkdir()
    (path / "a.txt").write_text("one", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


@pytest.fixture
def hook(repo: Path) -> RunHook:
    """Return a function that sends a hook event to the guard from the repo."""

    def run(hook_name: str, **kwargs: object) -> HookResult | None:
        return CommitGuard().on_hook(
            hook_name, logger=LOGGER, workspace_roots=[str(repo)], **kwargs
        )

    return run


def _with_remote(repo: Path) -> list[str]:
    """Commit the repo on `main`, point `origin/HEAD` and `origin/main` at it, create `pr` there, give `origin/pr` one commit beyond it, and return the git command for the repo."""
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "init"], check=True)
    subprocess.run([*git, "branch", "-M", "main"], check=True)
    subprocess.run([*git, "branch", "pr"], check=True)
    subprocess.run([*git, "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
    work = subprocess.run(
        [*git, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "work"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    subprocess.run([*git, "update-ref", "refs/remotes/origin/pr", work], check=True)
    subprocess.run(
        [*git, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"],
        check=True,
    )
    return git


@pytest.mark.parametrize(
    "marker",
    [
        "rebase-merge",
        "rebase-apply",
        "MERGE_HEAD",
        "CHERRY_PICK_HEAD",
        "REVERT_HEAD",
        "BISECT_LOG",
    ],
)
def test_push_of_head_is_blocked_while_an_operation_is_in_progress(
    hook: RunHook, repo: Path, marker: str
) -> None:
    git = _with_remote(repo)
    subprocess.run([*git, "tag", "v1.0"], check=True)
    (repo / ".git" / marker).mkdir()
    for command in ("git push --force-with-lease origin HEAD:pr", "git push"):
        blocked = hook("PreShell", command=command)
        assert blocked is not None and "in progress" in (blocked.block or "")
    for command in (
        "git push origin --delete old",
        "git push origin :old",
        "git push origin v1.0",
        "git push --tags",
        "git commit -m x",
        "git commit -m push",
    ):
        assert hook("PreShell", command=command) is None


def test_an_operation_in_another_worktree_leaves_the_push_unblocked(repo: Path) -> None:
    git = _with_remote(repo)
    other = repo.parent / "other"
    subprocess.run([*git, "worktree", "add", "-q", str(other), "-b", "w"], check=True)
    (repo / ".git" / "rebase-merge").mkdir()

    def push() -> HookResult | None:
        return CommitGuard().on_hook(
            "PreShell",
            logger=LOGGER,
            workspace_roots=[str(other)],
            command="git push origin HEAD:new",
        )

    assert push() is None
    (repo / ".git" / "worktrees" / "other" / "rebase-merge").mkdir()
    assert push() is not None


@pytest.mark.parametrize(
    ("checkout", "command"),
    [
        ("pr", "git push --force-with-lease origin HEAD:pr"),
        ("pr", "git push"),
        ("pr", "git -C {repo} push -u origin pr"),
        ("main", "git push origin HEAD:pr"),
        ("main", "git push origin +main:refs/heads/pr"),
        ("--detach", "git push origin HEAD:refs/heads/pr"),
    ],
)
def test_push_that_would_empty_a_remote_branch_is_blocked(
    hook: RunHook, repo: Path, checkout: str, command: str
) -> None:
    git = _with_remote(repo)
    subprocess.run([*git, "checkout", "-q", checkout], check=True)
    blocked = hook("PreShell", command=command.format(repo=repo))
    assert blocked is not None and "no commits beyond" in (blocked.block or "")
    assert hook("PreShell", command=command.format(repo=repo)) is None
    assert hook("PreShell", command=command.format(repo=repo)) is not None


def test_a_block_is_remembered_while_other_sessions_push(tmp_path: Path) -> None:
    repos = [tmp_path / str(index) for index in range(32)]

    with ThreadPoolExecutor(len(repos)) as sessions:
        first = list(sessions.map(lambda repo: _blocked_once(repo, "push"), repos))
        second = list(sessions.map(lambda repo: _blocked_once(repo, "push"), repos))

    assert all(first)
    assert not any(second)


def test_push_with_no_remote_checks_the_branch_remote(
    hook: RunHook, repo: Path
) -> None:
    git = _with_remote(repo)
    subprocess.run([*git, "checkout", "-q", "pr"], check=True)
    subprocess.run(
        [*git, "update-ref", "refs/remotes/fork/pr", "refs/remotes/origin/pr"],
        check=True,
    )
    subprocess.run([*git, "update-ref", "refs/remotes/origin/pr", "HEAD"], check=True)
    subprocess.run([*git, "config", "branch.pr.remote", "fork"], check=True)
    blocked = hook("PreShell", command="git push")
    assert blocked is not None and "fork/pr" in (blocked.block or "")


def test_push_that_leaves_a_remote_branch_its_commits_is_allowed(
    hook: RunHook, repo: Path
) -> None:
    git = _with_remote(repo)
    subprocess.run([*git, "tag", "v1.0"], check=True)
    subprocess.run([*git, "checkout", "-q", "--detach"], check=True)
    subprocess.run(
        [*git, "update-ref", "refs/remotes/origin/staging", "HEAD"], check=True
    )
    for command in (
        "git push origin HEAD:staging",
        "git push origin v1.0",
        "git push --tags",
        "git push origin HEAD:refs/heads/new",
        "git push origin main",
        "git push origin --delete pr",
        "git push origin :pr",
    ):
        assert hook("PreShell", command=command) is None

    subprocess.run([*git, "checkout", "-q", "pr"], check=True)
    (repo / "a.txt").write_text("two", encoding="utf-8")
    subprocess.run([*git, "commit", "-qam", "work"], check=True)
    assert hook("PreShell", command="git push") is None
    assert hook("PreShell", command="git push origin origin/main:pr") is not None

    subprocess.run([*git, "symbolic-ref", "-d", "refs/remotes/origin/HEAD"], check=True)
    assert hook("PreShell", command="git push origin origin/main:pr") is None


def test_does_nothing_with_the_guards_off(
    hook: RunHook, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _with_remote(repo)
    (repo / ".git" / "rebase-merge").mkdir()
    assert hook("PreShell", command="git push") is not None
    monkeypatch.delenv("CLINE_HOOKS_FRONTEND")
    assert hook("PreShell", command="git push") is None


@pytest.mark.real_io
def test_import_skips_the_shell_parser() -> None:
    check = (
        "import sys, llm_prompts.guards.commit_guard; "
        "print(sorted({'bashlex', 'jinja2'} & set(sys.modules)))"
    )
    completed = subprocess.run(
        [sys.executable, "-c", check], capture_output=True, text=True, check=True
    )
    assert completed.stdout.strip() == "[]"


@pytest.mark.real_io
def test_import_skips_the_sync_module() -> None:
    check = (
        "import sys, llm_prompts.guards.commit_guard; "
        "print('llm_prompts.git.main_sync' in sys.modules)"
    )
    completed = subprocess.run(
        [sys.executable, "-c", check], capture_output=True, text=True, check=True
    )
    assert completed.stdout.strip() == "False"
