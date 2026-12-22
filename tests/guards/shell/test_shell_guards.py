from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass, field
import json
import logging
from pathlib import Path
import subprocess
from typing import TYPE_CHECKING, Any, cast
from unittest.mock import MagicMock, patch

from cline_hooks.core.vocabulary import PluginScope
from cline_hooks.handlers import search_scope as search_scope_module
from cline_hooks.handlers.search_scope import MAX_SCAN_ENTRIES
import pytest

from llm_prompts.guards.shell import shell_guards as shell_guards_module
from llm_prompts.guards.shell.shell_guards import ShellGuardsPlugin

if TYPE_CHECKING:
    from collections.abc import Iterator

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


FAKE_HOME = Path("/fake/home")


@pytest.fixture
def fake_home(monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(FAKE_HOME))
    return FAKE_HOME


@dataclass
class FakeDirEntry:
    name: str
    path: str
    is_directory: bool = False
    is_symlink: bool = False

    def is_dir(self, *, follow_symlinks: bool = True) -> bool:
        return self.is_directory and (follow_symlinks or not self.is_symlink)


@dataclass
class FakeFilesystem:
    listings: dict[str, list[FakeDirEntry]] = field(default_factory=dict)
    gitignores: dict[str, str] = field(default_factory=dict)
    unreadable: set[str] = field(default_factory=set)

    def add_files(self, directory: str, count: int) -> str:
        entries = self.listings.setdefault(directory, [])
        for _ in range(count):
            name = f"file{len(entries)}.txt"
            entries.append(FakeDirEntry(name, f"{directory}/{name}"))
        return directory

    def add_directory(self, parent: str, name: str, *, symlink: bool = False) -> str:
        path = f"{parent}/{name}"
        self.listings.setdefault(parent, []).append(
            FakeDirEntry(name, path, is_directory=True, is_symlink=symlink)
        )
        self.listings.setdefault(path, [])
        return path

    def scandir(self, path: str) -> Iterator[FakeDirEntry]:
        if path in self.unreadable:
            raise PermissionError(path)
        if path not in self.listings:
            raise FileNotFoundError(path)
        return iter(self.listings[path])

    def read_text(self, path: Path, **_: str) -> str:
        if str(path) not in self.gitignores:
            raise FileNotFoundError(path)
        return self.gitignores[str(path)]


@pytest.fixture
def fake_filesystem(mocker: _Mocker) -> FakeFilesystem:
    filesystem = FakeFilesystem()
    mocker.patch("os.scandir", side_effect=filesystem.scandir)
    mocker.patch_object(
        Path, "read_text", autospec=True, side_effect=filesystem.read_text
    )
    return filesystem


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


class TestOversizedSearchGuard:
    def test_blocks_a_search_of_the_home_directory(self, fake_home: Path) -> None:
        result = _pre_shell("rg foo ~", [])
        assert result is not None
        assert result.block is not None
        assert "MUST narrow" in result.block
        assert "rg <pattern> <directory>" in result.block

    @pytest.mark.parametrize(
        ("command", "hint_shown"),
        [("rg foo", True), ("rg --max-depth 2 foo", False)],
    )
    def test_depth_hint_only_when_search_has_no_depth_bound(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        command: str,
        hint_shown: bool,
    ) -> None:
        for index in range(3):
            (tmp_path / f"f{index}.txt").touch()
        monkeypatch.setattr(search_scope_module, "MAX_SCAN_ENTRIES", 3)
        result = _pre_shell(command, [str(tmp_path)])
        assert result is not None
        assert result.block is not None
        assert ("or bound the depth" in result.block) is hint_shown

    def test_names_the_blocked_search_step_in_a_chain(self, fake_home: Path) -> None:
        result = _pre_shell("ls && rg foo ~", [])
        assert result is not None
        assert result.block is not None
        assert result.block.startswith("Blocked step: `rg foo ~`. Nothing ran.")
        assert "No other step ran either" in result.block.splitlines()[0]

    def test_names_find_for_a_find_of_the_home_directory(self, fake_home: Path) -> None:
        result = _pre_shell("find ~ -name foo", [])
        assert result is not None
        assert result.block is not None
        assert "find <directory> -name <pattern>" in result.block

    def test_allows_a_search_of_a_small_workspace(
        self, fake_filesystem: FakeFilesystem
    ) -> None:
        repo = fake_filesystem.add_files("/fake/repo", 1)
        assert _pre_shell("rg foo", [repo]) is None

    def test_pathless_search_without_workspace_uses_the_process_directory(
        self, fake_home: Path, mocker: _Mocker
    ) -> None:
        mocker.patch("os.getcwd", return_value=str(fake_home))
        result = _pre_shell("rg foo", [])
        assert result is not None
        assert result.block is not None

    @pytest.mark.parametrize(
        ("command", "scoped"),
        [
            ("cd ~ && rg foo | head", "cd ~ && rg foo /fake/repo | head"),
            ("cd ~ && grep -r foo > out", "cd ~ && grep -r foo /fake/repo > out"),
            (
                "cd ~ && rg a; cd / && rg b",
                "cd ~ && rg a /fake/repo; cd / && rg b /fake/repo",
            ),
            ("cd ~ && find -name '*.py'", "cd ~ && find /fake/repo -name '*.py'"),
            ("cd ~ && rg --files", "cd ~ && rg --files /fake/repo"),
        ],
    )
    def test_scopes_a_pathless_search_outside_the_workspace_to_the_workspace(
        self,
        fake_home: Path,
        fake_filesystem: FakeFilesystem,
        command: str,
        scoped: str,
    ) -> None:
        repo = fake_filesystem.add_files("/fake/repo", 1)
        result = _pre_shell(
            command, [repo], parameters={"command": command, "timeout": 5}
        )
        assert result is not None
        assert result.block is None
        assert result.updated_input == {"command": scoped, "timeout": 5}

    def test_blocks_a_pathless_search_when_the_workspace_is_oversized_too(
        self, fake_home: Path, fake_filesystem: FakeFilesystem
    ) -> None:
        repo = fake_filesystem.add_files("/fake/repo", MAX_SCAN_ENTRIES)
        result = _pre_shell("cd ~ && rg foo", [repo])
        assert result is not None
        assert result.block is not None

    def test_scopes_a_standalone_search_to_a_workspace_root_when_the_session_directory_is_oversized(
        self, fake_home: Path, fake_filesystem: FakeFilesystem
    ) -> None:
        repo = fake_filesystem.add_files("/fake/repo", 1)
        result = _pre_shell(
            "rg foo", [str(fake_home), repo], parameters={"command": "rg foo"}
        )
        assert result is not None
        assert result.updated_input == {"command": "rg foo /fake/repo"}

    def test_block_lists_the_repo_source_directories(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for name in ("src/a.py", "tests/b.py", ".github/c.yml", "README.md"):
            (tmp_path / name).parent.mkdir(exist_ok=True)
            (tmp_path / name).touch()
        git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "add", "."], check=True)
        subprocess.run([*git, "commit", "-qm", "x"], check=True)
        monkeypatch.setattr(search_scope_module, "MAX_SCAN_ENTRIES", 3)
        result = _pre_shell("rg foo", [str(tmp_path)])
        assert result is not None
        assert result.block is not None
        assert (
            f"source directories: `{tmp_path / 'src'}`, `{tmp_path / 'tests'}`."
            in result.block
        )

    def test_block_lists_small_subdirectories_when_there_is_no_repo(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for index in range(3):
            (tmp_path / "big").mkdir(exist_ok=True)
            (tmp_path / "big" / f"f{index}.txt").touch()
        (tmp_path / "small").mkdir()
        (tmp_path / "small" / "a.txt").touch()
        monkeypatch.setattr(search_scope_module, "MAX_SCAN_ENTRIES", 3)
        monkeypatch.setattr(shell_guards_module, "MAX_SCAN_ENTRIES", 3)
        result = _pre_shell("rg foo", [str(tmp_path)])
        assert result is not None
        assert result.block is not None
        assert f"small enough to search: `{tmp_path / 'small'}`." in result.block

    @pytest.mark.parametrize("start_directory", ["ignored", ".hidden"])
    def test_blocks_a_search_whose_workspace_root_would_skip_the_starting_directory(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, start_directory: str
    ) -> None:
        subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
        (tmp_path / ".gitignore").write_text("ignored/\n")
        start = tmp_path / start_directory
        start.mkdir()
        for index in range(3):
            (start / f"file{index}.txt").touch()
        monkeypatch.setattr(search_scope_module, "MAX_SCAN_ENTRIES", 3)
        result = _pre_shell(
            "rg foo", [str(start), str(tmp_path)], parameters={"command": "rg foo"}
        )
        assert result is not None
        assert result.block is not None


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
