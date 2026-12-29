from __future__ import annotations

from contextlib import ExitStack
import json
import logging
import subprocess
from typing import TYPE_CHECKING, Any, cast
from unittest.mock import MagicMock, patch

from cline_hooks.core.vocabulary import PluginScope
import pytest

from llm_prompts.guards.shell.shell_guards import ShellGuardsPlugin

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from cline_hooks.core.plugin import HookResult
    from pydantic import JsonValue

UNSUPPORTED_SYNTAX = ["ls $((1+2))", "case x in a) ls;; esac", "ls a'${b' x}"]
pytestmark = pytest.mark.real_io


class _Mocker:
    """A minimal stand-in for pytest-mock's fixture, which this repo does not use."""

    def __init__(self, stack: ExitStack) -> None:
        self._stack = stack

    def patch(self, target: str, **kwargs: Any) -> MagicMock:
        return cast("MagicMock", self._stack.enter_context(patch(target, **kwargs)))

    def patch_object(self, target: Any, attribute: str, **kwargs: Any) -> MagicMock:
        return cast(
            "MagicMock",
            self._stack.enter_context(patch.object(target, attribute, **kwargs)),
        )


def _git(path: Path, *args: str) -> None:
    subprocess.run(
        [
            "git",
            "-C",
            str(path),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            *args,
        ],
        check=True,
        capture_output=True,
    )


class _Repo:
    """A minimal stand-in for GitPython's Repo, which this repo does not use."""

    def __init__(self, path: Path) -> None:
        self.path = path

    @staticmethod
    def init(path: Path) -> None:
        _git(path, "init", "-b", "main")

    def worktree_add(self, destination: Path, branch: str) -> None:
        _git(self.path, "worktree", "add", str(destination), "-b", branch)


@pytest.fixture
def repo(tmp_path: Path) -> _Repo:
    _Repo.init(tmp_path)
    _git(tmp_path, "commit", "--allow-empty", "-m", "initial")
    return _Repo(tmp_path)


@pytest.fixture
def mocker() -> Iterator[_Mocker]:
    with ExitStack() as stack:
        yield _Mocker(stack)


def _pre_shell(
    command: str,
    workspace_roots: list[str],
    agent_id: str | None = None,
    parameters: dict[str, JsonValue] | None = None,
) -> HookResult | None:
    return ShellGuardsPlugin().on_hook(
        PluginScope.PRE_SHELL,
        logger=logging.getLogger("test"),
        command=command,
        task_id=f"t:{agent_id}" if agent_id else "t",
        workspace_roots=workspace_roots,
        agent_id=agent_id,
        parameters=parameters or {},
    )


@pytest.mark.parametrize("command", UNSUPPORTED_SYNTAX)
def test_allows_a_command_bashlex_cannot_parse(command: str) -> None:
    assert _pre_shell(command, []) is None


def _herdr_list(*linked_paths: str) -> str:
    workspaces = [
        {"workspace_id": f"w{index}", "worktree": {"checkout_path": path}}
        for index, path in enumerate(linked_paths)
    ]
    return json.dumps({"result": {"workspaces": workspaces}})


@pytest.fixture
def herdr_output(mocker: _Mocker) -> MagicMock:
    mocker.patch(
        "cline_hooks.handlers.guards.herdr_guard.shutil.which",
        return_value="/usr/bin/herdr",
    )
    run = mocker.patch("cline_hooks.handlers.guards.herdr_guard.subprocess.run")
    run.return_value.returncode = 0
    run.return_value.stdout = _herdr_list("/wt/linked")
    return run


class TestHerdrWorktreeGuard:
    def test_blocks_removing_a_worktree_a_workspace_links(
        self, herdr_output: MagicMock
    ) -> None:
        result = _pre_shell("git worktree remove /wt/linked", ["/repo"])
        assert result is not None
        assert result.block is not None
        assert "w0" in result.block
        assert "herdr workspace close w0" in result.block

    def test_resolves_relative_paths_against_the_workspace_root(
        self, herdr_output: MagicMock
    ) -> None:
        result = _pre_shell("git worktree remove --force linked", ["/wt"])
        assert result is not None
        assert result.block is not None

    def test_allows_removing_an_unlinked_worktree(
        self, herdr_output: MagicMock
    ) -> None:
        assert _pre_shell("git worktree remove /wt/other", ["/repo"]) is None

    def test_does_not_query_herdr_for_other_commands(
        self, herdr_output: MagicMock
    ) -> None:
        assert _pre_shell("git worktree list", ["/repo"]) is None
        herdr_output.assert_not_called()

    def test_fails_open_when_herdr_errors(self, herdr_output: MagicMock) -> None:
        herdr_output.return_value.returncode = 1
        assert _pre_shell("git worktree remove /wt/linked", ["/repo"]) is None

    def test_fails_open_on_unparseable_herdr_output(
        self, herdr_output: MagicMock
    ) -> None:
        herdr_output.return_value.stdout = "not json"
        assert _pre_shell("git worktree remove /wt/linked", ["/repo"]) is None

    def test_allows_removal_when_herdr_is_not_installed(
        self, herdr_output: MagicMock, mocker: _Mocker
    ) -> None:
        mocker.patch(
            "cline_hooks.handlers.guards.herdr_guard.shutil.which", return_value=None
        )
        assert _pre_shell("git worktree remove /wt/linked", ["/repo"]) is None
        herdr_output.assert_not_called()


class TestTruncatedBodyGuard:
    @pytest.mark.parametrize(
        "command",
        [
            "gh pr comment 3 --body 'text\n[more: offset 6000]'",
            "gh issue create --title t -b 'head\n[capped: 9000 chars, ref r1; result_fetch({ref, offset?})]\ntail'",
            "gh -R o/r issue edit 3 --body='text\n[more: offset 6000]\n'",
            "[[ -n x ]] && gh pr comment 3 --body 'text\n[more: offset 6000]'",
        ],
    )
    def test_blocks_an_inline_body_holding_a_truncation_marker(
        self, command: str
    ) -> None:
        result = _pre_shell(command, [])
        assert result is not None
        assert result.block is not None
        assert ("[more: offset" in result.block) or ("[capped:" in result.block)

    @pytest.mark.parametrize("option", ["--body-file ", "--body-file=", "-F ", "-F"])
    def test_blocks_a_body_file_holding_a_truncation_marker(
        self, tmp_path: Path, option: str
    ) -> None:
        (tmp_path / "body.md").write_text("text\n[more: offset 6000]\n")
        result = _pre_shell(f"gh pr create --title t {option}body.md", [str(tmp_path)])
        assert result is not None
        assert result.block is not None
        assert "[more: offset" in result.block

    @pytest.mark.parametrize(
        "command",
        [
            "gh pr comment 3 --body 'full text'",
            "gh pr comment 3 --body-file missing.md",
            "gh pr comment 3 --body-file -",
            "gh pr view 3 --comments",
            "echo 'text\n[more: offset 6000]'",
            "gh issue create -b 'The comment ends with `[more: offset 6000]`, so text is lost.'",
            "gh pr edit 3 --body 'Blocks a marker such as `[more: offset` or `[capped:`.'",
        ],
    )
    def test_allows_a_post_without_a_truncation_marker(
        self, tmp_path: Path, command: str
    ) -> None:
        assert _pre_shell(command, [str(tmp_path)]) is None


class TestGitStashGuard:
    @pytest.fixture
    def repo_with_worktree(self, repo: _Repo, tmp_path: Path) -> Path:
        repo.worktree_add(tmp_path.parent / f"{tmp_path.name}-linked", "linked")
        return tmp_path

    @pytest.mark.parametrize(
        "command",
        ["git stash", "git stash push -m wip", "git stash pop", "git -C . stash drop"],
    )
    def test_blocks_a_stash_when_the_repo_has_linked_worktrees(
        self, repo_with_worktree: Path, command: str
    ) -> None:
        result = _pre_shell(command, [str(repo_with_worktree)])
        assert result is not None
        assert result.block is not None
        assert "one stash list" in result.block
        assert "WIP commit" in result.block

    @pytest.mark.parametrize(
        "command", ["git stash list", "git stash show -p", "git status"]
    )
    def test_allows_a_read_only_command_when_the_repo_has_linked_worktrees(
        self, repo_with_worktree: Path, command: str
    ) -> None:
        assert _pre_shell(command, [str(repo_with_worktree)]) is None

    @pytest.mark.parametrize(
        "command", ["cd {other} && git stash", "git -C {other} stash"]
    )
    def test_blocks_a_stash_in_another_repo_with_linked_worktrees(
        self,
        repo: _Repo,
        repo_with_worktree: Path,
        tmp_path_factory: pytest.TempPathFactory,
        command: str,
    ) -> None:
        root = tmp_path_factory.mktemp("root")
        repo.init(root)
        result = _pre_shell(command.format(other=repo_with_worktree), [str(root)])
        assert result is not None
        assert result.block is not None
        assert "one stash list" in result.block

    @pytest.mark.parametrize(
        "command", ["cd {other} && git stash", "git -C {other} stash"]
    )
    def test_allows_a_stash_in_another_repo_without_worktrees_from_a_root_with_worktrees(
        self,
        repo: _Repo,
        repo_with_worktree: Path,
        tmp_path_factory: pytest.TempPathFactory,
        command: str,
    ) -> None:
        other = tmp_path_factory.mktemp("other")
        repo.init(other)
        assert (
            _pre_shell(command.format(other=other), [str(repo_with_worktree)]) is None
        )

    def test_allows_a_stash_when_the_repo_has_no_linked_worktrees(
        self, repo: _Repo, tmp_path: Path
    ) -> None:
        assert _pre_shell("git stash", [str(tmp_path)]) is None
