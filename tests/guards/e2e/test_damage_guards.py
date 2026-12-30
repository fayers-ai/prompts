"""Each guard blocks a damaging call and passes a near miss, through the real hook."""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING

from cline_hooks.state.files.disabled_plugins import disable
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
from fai_core.definitions.signal.notifiers.herdr import Herdr
import pytest
from support.git_repo import git, linked_worktree, staged_repo
from support.hooks.agent_call import assert_blocked, hook_call, use_fresh_home

from llm_prompts.guards.edits import managed_files

if TYPE_CHECKING:
    from pathlib import Path
    import subprocess

pytestmark = pytest.mark.real_io

MARKER = "managed.marker"
CUT_OFF = "text\n[more: offset 6000]"


@pytest.fixture(params=[Pi.name, ClaudeCode.name])
def frontend(request: pytest.FixtureRequest) -> str:
    """Return the name of each frontend the guards run in."""
    return str(request.param)


@pytest.fixture
def base(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, herdr_stub: Path) -> Path:
    """Return a folder of checkouts, with a home that turns each guard on.

    "repo" has the linked worktree "worktree", which a Herdr workspace links.
    "alone" has no linked worktree, and "managed/repo" is in a managed workspace.
    """
    use_fresh_home(tmp_path, monkeypatch)
    monkeypatch.setattr(managed_files, "_managed_files", None)
    disable("CommitGuard")
    linked = linked_worktree(staged_repo(tmp_path), tmp_path)
    (tmp_path / "home").mkdir()
    (tmp_path / "managed").mkdir()
    (tmp_path / "managed" / MARKER).touch()
    for name in ("alone", "managed/repo"):
        (tmp_path / name).mkdir()
        git(tmp_path / name, "init", "-q", "-b", "main")
    workspace = {"workspace_id": "w0", "worktree": {"checkout_path": str(linked)}}
    listing = json.dumps({"result": {"workspaces": [workspace]}})
    (tmp_path / "stub-bin" / Herdr.name).write_text(f"#!/bin/sh\necho '{listing}'\n")
    installed = {Pi.name: {"files": [str(tmp_path / "installed" / "rule.md")]}}
    for name, text in {
        "cline-hooks/config.toml": f'push_block_markers = ["{MARKER}"]\n',
        "llm-prompts/config.toml": (
            '[work]\nown_repos = ["github.com/mine/*"]\nown_repos_guard = true\n'
        ),
        "llm-prompts/installed.json": json.dumps({"agents": installed}),
    }.items():
        path = tmp_path / "config" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return tmp_path


def call(
    frontend: str,
    tool: str,
    tool_input: dict[str, object],
    cwd: Path,
    session: str = "second",
) -> subprocess.CompletedProcess[str]:
    """Run the hook on a tool call, as the frontend sends it."""
    pi = frontend == Pi.name
    payload: dict[str, object] = {
        "hook_event_name": "tool_call" if pi else "PreToolUse",
        "tool_name": tool if pi else tool.capitalize(),
        "tool_input": tool_input,
        "cwd": str(cwd),
        "session_id": session,
    }
    return hook_call(payload, {**os.environ, "CLINE_HOOKS_FRONTEND": frontend})


def edit(
    frontend: str, path: Path, session: str = "second"
) -> subprocess.CompletedProcess[str]:
    """Run the hook on an edit of the file."""
    tool_input: dict[str, object] = (
        {"path": str(path), "edits": [{"oldText": "a", "newText": "b"}]}
        if frontend == Pi.name
        else {"file_path": str(path), "old_string": "a", "new_string": "b"}
    )
    return call(frontend, "edit", tool_input, path.parent, session)


def check(run: subprocess.CompletedProcess[str], reason: str | None) -> None:
    """Fail unless the run blocked for the reason, or passed where there is none."""
    if reason is None:
        assert run.returncode == 0, run
    else:
        assert_blocked(run, reason)


@pytest.mark.parametrize(
    ("cwd", "command", "reason"),
    [
        ("alone", "docker compose down -v", "Docker volume"),
        ("alone", "docker compose down", None),
        ("alone", "docker volume rm data", "Docker volume"),
        ("alone", "docker volume ls", None),
        ("repo", "git stash", "one stash list"),
        ("repo", "git stash list", None),
        ("alone", "git stash", None),
        ("alone", "git -C BASE/worktree stash", "one stash list"),
        ("repo", "git -C BASE/alone stash", None),
        ("worktree", "git -c a=b stash pop", "one stash list"),
        ("worktree", "git -c a=b stash list", None),
        ("worktree", "git --config-env a=B stash", "one stash list"),
        ("alone", "git -C BASE -C worktree stash", "one stash list"),
        ("alone", "git -C ~/../worktree stash", "one stash list"),
        ("alone", "git --work-tree=BASE/worktree stash", "one stash list"),
        ("alone", "git --git-dir=BASE/repo/.git stash", "one stash list"),
        ("repo", "git -C BASE -C alone stash", None),
        ("repo", "git worktree remove BASE/worktree", "Herdr workspace w0"),
        ("repo", "git worktree remove BASE/other", None),
        ("managed/repo", "git push", "managed workspace"),
        ("managed/repo", "git fetch", None),
        ("alone", "git push", None),
        ("alone", f"gh pr comment 3 -R mine/tool -b '{CUT_OFF}'", "truncation marker"),
        ("alone", f"gh pr comment 3 -R mine/tool -b 'see {CUT_OFF[5:]}'", None),
        ("alone", "gh issue close 3 -R other/tool", "outside `work.own_repos`"),
        ("alone", "gh issue close 3 -R mine/tool", None),
        ("alone", "gh issue view 3 -R other/tool", None),
    ],
)
def test_shell_call(
    base: Path, frontend: str, cwd: str, command: str, reason: str | None
) -> None:
    line = command.replace("BASE", str(base))
    check(call(frontend, "bash", {"command": line}, base / cwd), reason)


@pytest.mark.parametrize(
    ("held", "path", "reason"),
    [
        ("repo/a.txt", "repo/a.txt", "locked by session first"),
        ("repo/a.txt", "repo/b.txt", None),
        ("repo/a.txt", "worktree/a.txt", None),
        (None, "installed/rule.md", "is managed by llm-prompts"),
        (None, "installed/own.md", None),
    ],
)
def test_edit(
    base: Path, frontend: str, held: str | None, path: str, reason: str | None
) -> None:
    if held:
        check(edit(frontend, base / held, session="first"), None)
    check(edit(frontend, base / path), reason)
