"""Tests for the guard that sends registered repos' PR calls to `contribute`."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from support.git_repo import git

from llm_prompts.guards.pr.contribute import ContributeGuard

if TYPE_CHECKING:
    from cline_hooks.core.plugin import HookResult


def _guard(command: str) -> HookResult | None:
    return ContributeGuard().on_hook(
        "PreShell",
        logger=logging.getLogger("test"),
        command=command,
        workspace_roots=["/work"],
    )


@pytest.fixture
def pi_frontend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")


pytestmark = pytest.mark.usefixtures("pi_frontend")


@pytest.mark.parametrize(
    ("command", "use"),
    [
        (
            "gh pr create --fill --repo fayers-ai/prompts",
            "contribute open --repo fayers-ai/prompts",
        ),
        ("gh pr create -R fayers-ai/ci --fill", "contribute open --repo fayers-ai/ci"),
        (
            "gh pr ready 3 -R fayers-ai/hooks",
            "contribute ready --repo fayers-ai/hooks --tier <tier>",
        ),
        (
            "gh pr ready 4 -R fayers-ai/.github",
            "contribute ready --repo fayers-ai/.github --tier <tier>",
        ),
        (
            "gh pr merge 3 --auto --squash -R fayers-ai/memory",
            "contribute ready --repo fayers-ai/memory",
        ),
        (
            "gh api -X POST repos/fayers-ai/ci/pulls -f title=x",
            "contribute open --repo fayers-ai/ci",
        ),
        (
            "gh api repos/fayers-ai/prompts/pulls -f title=x",
            "contribute open --repo fayers-ai/prompts",
        ),
        (
            "gh api -X PATCH repos/fayers-ai/ci/pulls/7 -F draft=false",
            "contribute ready --repo fayers-ai/ci --tier <tier>",
        ),
        (
            "gh api repos/fayers-ai/prompts/pulls/7 --method PATCH -f draft=false",
            "contribute ready --repo fayers-ai/prompts --tier <tier>",
        ),
    ],
)
def test_blocks_gh_in_a_registered_repo(command: str, use: str) -> None:
    result = _guard(command)
    assert result is not None
    assert f"`fai-prompts {use}" in (result.block or "")


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create --fill --repo other/app",
        "gh pr create --fill --repo other/prompts",
        "gh pr merge 3 --squash -R fayers-ai/prompts",
        "gh pr view 3 -R fayers-ai/prompts",
        "gh pr ready 3 --undo -R fayers-ai/prompts",
        "gh api repos/fayers-ai/ci/pulls",
        "gh api -X GET repos/fayers-ai/ci/pulls -f state=open",
        "gh api -X PATCH repos/fayers-ai/ci/pulls/7 -F draft=true",
        "gh api -X PATCH repos/fayers-ai/ci/pulls/7 -f title=x",
        "fai-prompts contribute open --repo fayers-ai/ci",
    ],
)
def test_allows_other_commands(command: str) -> None:
    assert _guard(command) is None


def test_pi_ready_command_template_matches_the_block() -> None:
    from llm_prompts.pi.fork_limits import contribute_setting

    result = _guard("gh pr ready 3 -R fayers-ai/hooks")
    command = str(contribute_setting()["ready"]).format(
        repo="fayers-ai/hooks", number="<number>"
    )

    assert result
    assert result.block
    assert f"`{command}`" in result.block


def _delegate_guard(command: str) -> HookResult | None:
    return ContributeGuard().on_hook(
        "PreShell",
        logger=logging.getLogger("test"),
        command=command,
        workspace_roots=["/work"],
        agent_id="delegate-1",
    )


@pytest.mark.parametrize(
    "command",
    [
        "fai-prompts contribute sync --apply",
        "cd /work && fai-prompts contribute sync --tool pi --apply",
    ],
)
def test_delegate_sync_apply_blocked(command: str) -> None:
    result = _delegate_guard(command)
    assert result is not None
    assert "merged branches and worktrees" in (result.block or "")


@pytest.mark.parametrize(
    "command",
    ["fai-prompts contribute sync", "fai-prompts contribute update --apply"],
)
def test_delegate_dry_run_allowed(command: str) -> None:
    assert _delegate_guard(command) is None


def test_main_session_sync_apply_allowed() -> None:
    assert _guard("fai-prompts contribute sync --apply") is None


def test_child_env_alone_is_not_a_delegate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PI_CONTEXT_CHILD", "1")
    assert _guard("fai-prompts contribute sync --apply") is None


@pytest.mark.real_io
@pytest.mark.parametrize(
    "command", ["gh pr ready 3", "gh pr merge 3 --auto --squash", "gh pr ready"]
)
def test_blocks_ready_in_a_fork_clone_of_a_registered_repo(
    command: str, tmp_path: Path
) -> None:
    git(tmp_path, "init", "-q")
    git(tmp_path, "remote", "add", "origin", "https://github.com/alice/prompts.git")
    result = ContributeGuard().on_hook(
        "PreShell",
        logger=logging.getLogger("test"),
        command=command,
        workspace_roots=[str(tmp_path)],
    )
    assert result
    assert "contribute ready" in (result.block or "")


SYNC_APPLY = "fai-prompts contribute sync --tool llm-prompts --apply --only fix/x"
GRANT_LINE = "GRANT contribute-sync-apply fix/x"


def _entry(task: str, entry_id: str) -> dict[str, Any]:
    return {
        "type": "message",
        "id": entry_id,
        "message": {"role": "user", "content": [{"type": "text", "text": task}]},
    }


def _transcript(
    tmp_path: Path,
    *tasks: str,
    inherited: tuple[str, ...] = (),
    header: bool = True,
    boundary: str | None = None,
) -> Path:
    path = tmp_path / "session.jsonl"
    entries = [_entry(t, f"i{n}") for n, t in enumerate(inherited)]
    entries += [_entry(t, f"o{n}") for n, t in enumerate(tasks)]
    fork = {"inherited": boundary or (f"i{len(inherited) - 1}" if inherited else None)}
    head = {"type": "session", "id": "s", "piContextFork": fork if inherited else {}}
    lines = ([head] if header else []) + entries
    path.write_text("\n".join(map(json.dumps, lines)) + "\n", encoding="utf-8")
    return path


def _blocked(path: Path, command: str = SYNC_APPLY) -> bool:
    result = ContributeGuard().on_hook(
        "PreShell",
        logger=logging.getLogger("test"),
        command=command,
        workspace_roots=["/work"],
        agent_id="delegate-1",
        transcript_path=str(path),
    )
    return result is not None


def test_delegate_sync_apply_allowed_with_token_for_its_branch(tmp_path: Path) -> None:
    path = _transcript(tmp_path, f"{GRANT_LINE}\nDo the work, then report.")
    assert not _blocked(path)
    reordered = SYNC_APPLY.replace(
        "--tool llm-prompts --apply --only fix/x",
        "--only=fix/x --apply --tool llm-prompts",
    )
    assert not _blocked(path, reordered)


CARD = "Your context is a fork.\n\nYou are a writer. Work in your worktree.\n\n"


def test_cold_delegate_sync_apply_allowed_after_a_role_card(tmp_path: Path) -> None:
    path = _transcript(tmp_path, f"{CARD}Task: {GRANT_LINE}\nDo the work.")
    assert not _blocked(path)


def test_cold_delegate_sync_apply_blocked_for_a_grant_in_the_card(
    tmp_path: Path,
) -> None:
    path = _transcript(tmp_path, f"{GRANT_LINE}\nCard.\n\nTask: Report only.")
    assert _blocked(path)


def test_cold_summary_quoting_a_grant_task_is_blocked(tmp_path: Path) -> None:
    head = "Worktree: /w\n\nSummary of the session you fork from:\n"
    summary = f"{head}Task: {GRANT_LINE}\n\nmore"
    path = _transcript(tmp_path, f"{summary}\n\nTask: Report only.")
    assert _blocked(path)


def test_marker_constants_match_the_typescript_sources() -> None:
    from llm_prompts.guards.pr import contribute

    root = (
        Path(contribute.__file__).parents[2] / "prompts/pi/extensions/pi-context/forks"
    )
    summary = (root / "summary.ts").read_text(encoding="utf-8")
    seed = (root / "seed.ts").read_text(encoding="utf-8")
    for const, text in (
        (contribute._PAST_SUMMARY_END, summary),
        (contribute._COLD_SUMMARY_HEAD, summary),
        (contribute._REF_BLOCK, seed),
    ):
        assert json.dumps(const) in text


def test_delegate_sync_apply_allowed_after_inherited_entries(tmp_path: Path) -> None:
    assert not _blocked(_transcript(tmp_path, GRANT_LINE, inherited=("parent chat",)))


def test_delegate_sync_apply_blocked_for_another_branch(tmp_path: Path) -> None:
    path = _transcript(tmp_path, GRANT_LINE)
    assert _blocked(path, SYNC_APPLY.replace("fix/x", "other"))


@pytest.mark.parametrize(
    "command",
    [
        SYNC_APPLY.replace(" --only fix/x", ""),
        SYNC_APPLY + " --only fix/x",
        SYNC_APPLY + " --only other",
    ],
)
def test_delegate_sync_apply_blocked_without_one_only(
    tmp_path: Path, command: str
) -> None:
    assert _blocked(_transcript(tmp_path, GRANT_LINE), command)


def test_delegate_sync_apply_blocked_when_token_is_inherited(tmp_path: Path) -> None:
    path = _transcript(tmp_path, "Report only.", inherited=(GRANT_LINE,))
    assert _blocked(path)


@pytest.mark.parametrize(
    "task",
    [
        f"Do the work.\n{GRANT_LINE}",
        f"\n{GRANT_LINE}",
        f"> {GRANT_LINE}",
        f"The lead may send {GRANT_LINE} later.",
        f"{GRANT_LINE} now",
        GRANT_LINE.lower(),
        f"    {GRANT_LINE}",
        f" {GRANT_LINE}",
        f"\t{GRANT_LINE}",
    ],
)
def test_delegate_sync_apply_blocked_for_a_changed_token_line(
    tmp_path: Path, task: str
) -> None:
    assert _blocked(_transcript(tmp_path, task))


def test_delegate_sync_apply_allowed_for_a_padded_first_line(tmp_path: Path) -> None:
    assert not _blocked(_transcript(tmp_path, f"{GRANT_LINE}  \nDo the work."))


@pytest.mark.parametrize(
    "task",
    [
        f"```\n{GRANT_LINE}\n```\nDone.",
        f"Example:\n```\n{GRANT_LINE}\n```",
        f"~~~text\n{GRANT_LINE}\n~~~",
        f"```\n{GRANT_LINE}",
    ],
)
def test_delegate_sync_apply_blocked_for_a_token_in_a_code_fence(
    tmp_path: Path, task: str
) -> None:
    assert _blocked(_transcript(tmp_path, task))


def test_delegate_sync_apply_blocked_when_token_is_in_a_later_message(
    tmp_path: Path,
) -> None:
    assert _blocked(_transcript(tmp_path, "Report only.", GRANT_LINE))


def test_delegate_sync_apply_blocked_without_session_header(tmp_path: Path) -> None:
    assert _blocked(_transcript(tmp_path, GRANT_LINE, header=False))


def test_delegate_sync_apply_blocked_with_no_own_message(tmp_path: Path) -> None:
    assert _blocked(_transcript(tmp_path, inherited=(GRANT_LINE,)))
    gone = _transcript(tmp_path, GRANT_LINE, inherited=("a",), boundary="gone")
    assert _blocked(gone)


def _claude(
    tmp_path: Path,
    sub: list[dict[str, Any]] | None,
    parent: str = "chat",
) -> str:
    main = tmp_path / "main.jsonl"
    main.write_text(json.dumps(_claude_user(parent)) + "\n", encoding="utf-8")
    if sub is not None:
        folder = tmp_path / "main" / "subagents"
        folder.mkdir(parents=True, exist_ok=True)
        lines = "\n".join(map(json.dumps, sub)) + "\n"
        (folder / "agent-a1.jsonl").write_text(lines, encoding="utf-8")
    return str(main)


def _claude_user(content: object) -> dict[str, Any]:
    return {"type": "user", "message": {"role": "user", "content": content}}


def _claude_blocked(transcript: str) -> bool:
    result = ContributeGuard().on_hook(
        "PreShell",
        logger=logging.getLogger("test"),
        command=SYNC_APPLY,
        workspace_roots=["/work"],
        agent_id="a1",
        transcript_path=transcript,
    )
    return result is not None


def test_claude_subagent_sync_apply_allowed_with_grant_in_its_task(
    tmp_path: Path,
) -> None:
    task = _claude_user(f"{GRANT_LINE}\nDo the work.")
    assert not _claude_blocked(_claude(tmp_path, [task]))
    block = _claude_user([{"type": "text", "text": GRANT_LINE}])
    assert not _claude_blocked(_claude(tmp_path, [block]))


def test_claude_subagent_sync_apply_allowed_from_subagent_transcript_path(
    tmp_path: Path,
) -> None:
    _claude(tmp_path, [_claude_user(GRANT_LINE)])
    sub = tmp_path / "main" / "subagents" / "agent-a1.jsonl"
    assert not _claude_blocked(str(sub))


def test_claude_subagent_task_marker_is_not_stripped(tmp_path: Path) -> None:
    task = _claude_user(f"Card.\n\nTask: {GRANT_LINE}")
    assert _claude_blocked(_claude(tmp_path, [task]))


def test_claude_subagent_sync_apply_blocked_without_grant(tmp_path: Path) -> None:
    assert _claude_blocked(_claude(tmp_path, [_claude_user("Report only.")]))


def test_claude_subagent_sync_apply_blocked_for_grant_only_in_parent(
    tmp_path: Path,
) -> None:
    sub = [_claude_user("Report only.")]
    assert _claude_blocked(_claude(tmp_path, sub, parent=GRANT_LINE))


def test_claude_subagent_sync_apply_blocked_for_later_or_tool_result_grant(
    tmp_path: Path,
) -> None:
    result = _claude_user(
        [{"type": "tool_result", "tool_use_id": "t", "content": GRANT_LINE}]
    )
    later = [_claude_user("Report only."), _claude_user(GRANT_LINE)]
    assert _claude_blocked(_claude(tmp_path, later))
    assert _claude_blocked(_claude(tmp_path, [result]))


def test_claude_subagent_sync_apply_blocked_for_another_branch(tmp_path: Path) -> None:
    task = _claude_user("GRANT contribute-sync-apply other/branch")
    assert _claude_blocked(_claude(tmp_path, [task]))


def test_claude_subagent_sync_apply_blocked_without_subagent_file(
    tmp_path: Path,
) -> None:
    assert _claude_blocked(_claude(tmp_path, None, parent=GRANT_LINE))
