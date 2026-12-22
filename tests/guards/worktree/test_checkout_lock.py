from __future__ import annotations

import importlib.metadata
import io
import json
import logging
from pathlib import Path
import shlex
import time
from typing import Any
from unittest.mock import MagicMock, patch

from cline_hooks._main import _run_hook, main
from cline_hooks.core.host.install import binary_names
from cline_hooks.core.plugin import (
    HookResult,
    HooksPlugin,
    collect_hook_results,
    plugins_override,
)
from cline_hooks.core.protocol import set_protocol
from cline_hooks.core.vocabulary import CanonicalTool
from cline_hooks.frontends.pi import PiProtocol
import git
import pytest

from llm_prompts.guards.worktree.checkout_lock import (
    LOCK_TTL_SECONDS,
    UNLOCK_COMMAND,
    CheckoutLockPlugin,
    _git_dir_of,
)

UNSUPPORTED_SYNTAX = ["ls $((1+2))", "case x in a) ls;; esac", "ls a'${b' x}"]
COMMIT = "git commit -m x"
WRITE = "echo hi > a.txt"
PI = PiProtocol.frontend_spec.name if PiProtocol.frontend_spec else ""
FRONTENDS = {
    PI: ("tool_call", "bash", "agent_settled", "session_shutdown", {"agent_id": "x"}),
    "claude": ("PreToolUse", "Bash", "Stop", "SessionEnd", {}),
}

pytestmark = [pytest.mark.real_io, pytest.mark.usefixtures("pi_protocol")]


@pytest.fixture
def pi_protocol(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("cline_hooks.core.protocol._active_protocol", None)
    set_protocol(PiProtocol())


@pytest.fixture
def primary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    trees = [tmp_path / "primary", tmp_path / "linked"]
    for tree in trees:
        tree.mkdir()

    def git_dir_of(path: str) -> str | None:
        return next(
            (
                str(tree.with_suffix(".git"))
                for tree in trees
                if Path(path).is_relative_to(tree)
            ),
            None,
        )

    monkeypatch.setattr(
        "llm_prompts.guards.worktree.checkout_lock._git_dir_of", git_dir_of
    )
    monkeypatch.setattr(
        "cline_hooks.core.shared.checkout_locks._git_dir_of", git_dir_of
    )
    return trees[0]


def _fire(hook: str, root: Path, session: str, **kwargs: object) -> HookResult | None:
    return CheckoutLockPlugin().on_hook(
        hook,
        logger=logging.getLogger("test"),
        task_id=session,
        workspace_roots=[str(root)],
        **kwargs,
    )


def _accepted(
    result: HookResult | None,
    root: Path,
    session: str,
    tool: str,
    parameters: dict[str, Any],
) -> HookResult | None:
    """Return the check's result, or the accepted call's lock-taking result."""
    if result is not None and result.block:
        return result
    taken = _fire("ToolAccepted", root, session, tool_name=tool, parameters=parameters)
    return taken if taken is not None and taken.block else result


def _edit(root: Path, session: str, name: str, *extra: str) -> HookResult | None:
    parameters: dict[str, Any] = {"path": name}
    if extra:
        parameters["paths"] = [name, *extra]
    result = _fire(
        "PreToolUse",
        root,
        session,
        tool_name=CanonicalTool.EDIT,
        parameters=parameters,
    )
    return _accepted(result, root, session, CanonicalTool.EDIT, parameters)


def _check_shell(root: Path, session: str, command: str) -> HookResult | None:
    return _fire(
        "PreShell",
        root,
        session,
        tool_name=CanonicalTool.SHELL,
        command=command,
        parameters={"command": command, "timeout": 5},
    )


def _accept(root: Path, session: str, command: str) -> HookResult | None:
    return _fire(
        "ToolAccepted",
        root,
        session,
        tool_name=CanonicalTool.SHELL,
        parameters={"command": command},
    )


def _shell(root: Path, session: str, command: str) -> HookResult | None:
    result = _check_shell(root, session, command)
    if result is not None and result.updated_input is not None:
        command = str(result.updated_input["command"])
    return _accepted(result, root, session, CanonicalTool.SHELL, {"command": command})


@pytest.mark.parametrize("command", UNSUPPORTED_SYNTAX)
def test_allows_a_command_bashlex_cannot_parse(primary: Path, command: str) -> None:
    assert _shell(primary, "s1", command) is None


@pytest.mark.parametrize(
    ("first", "second", "blocked"),
    [
        (WRITE, WRITE, True),
        ("sed -i s/a/b/ a.txt", WRITE, True),
        ("echo hi | tee a.txt", WRITE, True),
        ("cp b.txt a.txt", WRITE, True),
        ("mv a.txt b.txt", WRITE, True),
        ("cp a.txt b.txt", WRITE, False),
        ("mkdir d && cp b.txt c.txt d", "echo hi > d/c.txt", True),
        (WRITE, "echo hi > b.txt", False),
        (COMMIT, WRITE, True),
        (WRITE, COMMIT, True),
        (COMMIT, "git status", False),
        (COMMIT, "git push origin main", False),
        (COMMIT, "echo hi > TMP/loose.txt", False),
        (COMMIT, "git -C $HOME/no-such-dir-here add x", False),
        ("cd LINKED && " + COMMIT, "git -C LINKED add x", True),
        ("git -C LINKED commit -m x", COMMIT, False),
    ],
)
def test_another_session_is_blocked_only_by_a_conflicting_lock(
    primary: Path, first: str, second: str, blocked: bool
) -> None:
    linked = primary.with_name("linked")
    first, second = (
        c.replace("LINKED", str(linked)).replace("TMP", str(primary.parent))
        for c in (first, second)
    )
    assert _shell(primary, "s1", first) is None
    result = _shell(primary, "s2", second)
    assert bool(result and result.block) is blocked
    if blocked:
        assert "cline-hook unlock" in str(result and result.block)
        assert _shell(primary, "s1", second) is None


def test_an_edit_of_several_files_locks_each_of_them(primary: Path) -> None:
    _edit(primary, "s1", "a.txt", "b.txt")
    result = _edit(primary, "s2", "b.txt")
    assert result is not None
    assert result.block


def test_lock_is_free_after_the_ttl(primary: Path) -> None:
    _shell(primary, "s1", COMMIT)
    with patch(
        "llm_prompts.guards.worktree.checkout_lock._clock",
        return_value=time.time() + LOCK_TTL_SECONDS + 1,
    ):
        assert _edit(primary, "s2", "a.txt") is None


def _unlock(
    primary: Path, monkeypatch: pytest.MonkeyPatch, session: str, args: str
) -> None:
    rewritten = _shell(primary, session, f"{binary_names()[0]} unlock {args}".rstrip())
    assert rewritten is not None
    assert rewritten.updated_input is not None
    assert rewritten.updated_input["timeout"] == 5
    monkeypatch.chdir(primary)
    monkeypatch.setattr("sys.argv", shlex.split(rewritten.updated_input["command"]))
    with pytest.raises(SystemExit):
        main()


@pytest.mark.parametrize(
    ("args", "freed", "kept"), [("a.txt", "a.txt", "b.txt"), ("", "b.txt", None)]
)
def test_unlock_drops_the_sessions_locks(
    primary: Path,
    monkeypatch: pytest.MonkeyPatch,
    args: str,
    freed: str,
    kept: str | None,
) -> None:
    _edit(primary, "s1", "a.txt")
    _edit(primary, "s1", "b.txt")
    _unlock(primary, monkeypatch, "s1", args)
    assert _edit(primary, "s2", freed) is None
    assert kept is None or _edit(primary, "s2", kept) is not None


def test_unlock_never_drops_another_sessions_lock(
    primary: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    linked = primary.with_name("linked")
    (linked / ".git").touch()
    _edit(primary, "s1", "a.txt")
    _shell(primary, "s1", f"cd {linked} && {COMMIT}")
    _unlock(primary, monkeypatch, "s2", "a.txt")
    _unlock(primary, monkeypatch, "s2", str(linked))
    assert _edit(primary, "s2", "a.txt") is not None
    assert _shell(primary, "s2", f"cd {linked} && {COMMIT}") is not None


def test_unlock_of_a_worktree_drops_the_sessions_whole_tree_lock(
    primary: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    linked = primary.with_name("linked")
    (linked / ".git").touch()
    _shell(primary, "s1", f"cd {linked} && {COMMIT}")
    _unlock(primary, monkeypatch, "s1", str(linked))
    assert _shell(primary, "s2", f"cd {linked} && {COMMIT}") is None


def _hook(frontend: str, session: str, cwd: Path, event: str, command: str = "") -> int:
    pre_tool, tool, idle, end, extra = FRONTENDS[frontend]
    events: dict[str, dict[str, object]] = {
        "shell": {
            "hook_event_name": pre_tool,
            "tool_name": tool,
            "tool_input": {"command": command},
        },
        "idle": {"hook_event_name": idle},
        "end": {"hook_event_name": end},
    }
    payload = {"session_id": session, "cwd": str(cwd), **extra, **events[event]}
    with (
        plugins_override([CheckoutLockPlugin()]),
        patch("sys.stdin", io.StringIO(json.dumps(payload))),
        pytest.raises(SystemExit) as exit_info,
    ):
        _run_hook()
    return int(exit_info.value.code or 0)


@pytest.mark.parametrize("frontend", FRONTENDS)
@pytest.mark.parametrize("operation", [True, False])
def test_turn_end_frees_the_tree_lock_unless_a_git_operation_runs(
    primary: Path, frontend: str, operation: bool
) -> None:
    linked = primary.with_name("linked")
    rebase = f"cd {linked} && git rebase main"
    assert _hook(frontend, "s1", primary, "shell", rebase) == 0
    assert _hook(frontend, "s2", primary, "shell", rebase) == 2
    if operation:
        (linked.with_suffix(".git") / "rebase-merge").mkdir(parents=True)
    _hook(frontend, "s1", primary, "idle")
    assert _hook(frontend, "s2", primary, "shell", rebase) == (2 if operation else 0)
    _hook(frontend, "s1", primary, "end")
    assert _hook(frontend, "s2", primary, "shell", rebase) == 0


def test_lock_is_freed_once_the_owning_process_has_exited(primary: Path) -> None:
    assert _hook(PI, "s1", primary, "shell", COMMIT) == 0
    assert _hook(PI, "s2", primary, "shell", COMMIT) == 2
    with patch(
        "llm_prompts.guards.worktree.checkout_lock.os.kill",
        side_effect=ProcessLookupError,
    ):
        assert _hook(PI, "s2", primary, "shell", COMMIT) == 0


def test_git_dir_of_gives_each_worktree_its_own_git_directory(tmp_path: Path) -> None:
    main_repo = git.Repo.init(tmp_path / "main", initial_branch="main")
    with main_repo.config_writer() as config:
        config.set_value("user", "name", "Test").set_value(
            "user", "email", "test@example.com"
        )
    main_repo.index.commit("initial", skip_hooks=True)
    main_repo.git.worktree("add", str(tmp_path / "other"), "-b", "feature")
    assert _git_dir_of(str(tmp_path / "main" / "not-yet" / "new.txt")) == str(
        main_repo.git_dir
    )
    assert _git_dir_of(str(tmp_path / "other")) not in {None, str(main_repo.git_dir)}
    assert _git_dir_of(str(tmp_path / "loose.txt")) is None


@pytest.mark.parametrize(
    "missing",
    [
        {"side_effect": importlib.metadata.PackageNotFoundError},
        {"return_value": MagicMock(entry_points=[])},
    ],
)
def test_a_cold_server_without_metadata_still_judges_shell_calls(
    primary: Path, missing: dict[str, Any]
) -> None:
    with patch("cline_hooks.core.host.install.distribution", **missing):
        assert _shell(primary, "s1", "echo hi") is None
        assert _shell(primary, "s1", COMMIT) is None
        assert _shell(primary, "s2", COMMIT) is not None
        assert _shell(primary, "s1", "cline-hook unlock") is not None


def test_a_server_that_read_the_metadata_survives_its_removal(primary: Path) -> None:
    binary_names()
    with patch(
        "cline_hooks.core.host.install.distribution",
        side_effect=importlib.metadata.PackageNotFoundError,
    ):
        assert _shell(primary, "s1", "echo hi") is None


class _Blocker(HooksPlugin):
    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        return HookResult(block="no")


def test_a_call_another_plugin_blocks_takes_no_lock(primary: Path) -> None:
    result = collect_hook_results(
        [CheckoutLockPlugin(), _Blocker()],
        "PreToolUse",
        task_id="s1",
        workspace_roots=[str(primary)],
        tool_name=CanonicalTool.EDIT,
        parameters={"path": "a.txt"},
    )
    assert result.block == "no"
    assert _edit(primary, "s2", "a.txt") is None


def test_a_blocked_compound_command_leaves_no_lock_from_its_earlier_commands(
    primary: Path,
) -> None:
    _shell(primary, "s1", "echo hi > b.txt")
    result = _shell(primary, "s2", f"{WRITE} && echo hi > b.txt")
    assert result is not None
    assert result.block
    assert _edit(primary, "s3", "a.txt") is None


def test_a_batch_that_loses_a_race_takes_no_lock(primary: Path) -> None:
    command = f"{WRITE} && echo hi > b.txt"
    assert _check_shell(primary, "s2", command) is None
    _accept(primary, "s1", "echo hi > b.txt")
    result = _accept(primary, "s2", command)
    assert result is not None
    assert result.block
    assert _accept(primary, "s3", WRITE) is None


def test_writes_before_an_unlock_are_checked_and_locked(primary: Path) -> None:
    command = f"{WRITE} && {UNLOCK_COMMAND}"
    result = _shell(primary, "s1", command)
    assert result is not None
    assert result.updated_input is not None
    assert _edit(primary, "s2", "a.txt") is not None
    blocked = _check_shell(primary, "s2", command)
    assert blocked is not None
    assert blocked.block


def test_only_taking_a_lock_needs_writable_lock_state(
    primary: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _shell(primary, "s2", WRITE)

    def refuse(*_: object, **__: object) -> None:
        raise OSError("lock state is not writable")

    monkeypatch.setattr(
        "llm_prompts.guards.worktree.checkout_lock.updated_json", refuse
    )
    assert _shell(primary, "s1", "ls -l") is None
    assert _edit(primary, "s1", str(primary.parent / "loose.txt")) is None
    result = _check_shell(primary, "s1", WRITE)
    assert result is not None
    assert result.block
