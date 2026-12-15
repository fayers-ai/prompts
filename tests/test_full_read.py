"""Tests for the guard that makes an agent read skill and rule files in full."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from llm_prompts.guards.full_read import FullReadGuard
from llm_prompts.render.manifest import write_manifest

if TYPE_CHECKING:
    from cline_hooks.core.plugin import HookResult

pytestmark = pytest.mark.platform_specific

LOGGER = logging.getLogger("test")


@pytest.fixture
def skill(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Turn the guards on and return a small skill file."""
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")
    path = tmp_path / "skills" / "demo" / "SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text("".join(f"line {n}\n" for n in range(1, 101)))
    return path


def read_result(
    path: Path, offset: int | None = None, limit: int | None = None, task: str = "t"
) -> HookResult | None:
    """Return the guard's result for a pi read of the file."""
    parameters: dict[str, object] = {"path": path.name}
    if limit is not None:
        start = offset or 1
        parameters |= {"start_line": start, "end_line": start + limit - 1}
    elif offset is not None:
        parameters["start_line"] = offset
    return FullReadGuard().on_hook(
        "PreToolUse",
        logger=LOGGER,
        task_id=task,
        tool_name="read_file",
        parameters=parameters,
        workspace_roots=[str(path.parent)],
    )


def read(
    path: Path, offset: int | None = None, limit: int | None = None, task: str = "t"
) -> bool:
    """Report whether the guard blocks a pi read of the file."""
    result = read_result(path, offset, limit, task)
    return result is not None and bool(result.block)


def shell(command: str, cwd: Path, task: str = "t") -> bool:
    """Report whether the guard blocks, rewrites or annotates the shell line."""
    result = hook_result(command, cwd, task)
    return result is not None and bool(
        result.block or result.updated_input or result.notes
    )


def guarded(command: str, cwd: Path, task: str = "t") -> bool:
    """Report whether the guard blocks or annotates the shell line, not rewrites it."""
    result = hook_result(command, cwd, task)
    return (
        result is not None
        and bool(result.block or result.notes)
        and not result.updated_input
    )


def test_a_skill_or_rule_file_must_be_read_in_full(skill: Path, tmp_path: Path) -> None:
    rule = tmp_path / ".pi" / "rules" / "shell.md"
    rule.parent.mkdir(parents=True)
    rule.write_text("a\nb\nc\n")
    doc = tmp_path / "docs" / "rules" / "no-console.md"
    doc.parent.mkdir(parents=True)
    doc.write_text("a\nb\nc\n")
    other = tmp_path / "notes.md"
    other.write_text("a\nb\nc\n")
    part = skill.parent / "references" / "part.md"
    part.parent.mkdir()
    part.write_text("a\nb\nc\n")

    for guarded_file in (skill, rule, part):
        result = read_result(guarded_file, limit=1, task=guarded_file.name)
        assert result is not None
        assert not result.block
        assert guarded_file.read_text() in "".join(result.notes)
    assert not read(other, limit=1)
    assert not read(doc, limit=1)
    assert not read(skill, limit=100)
    assert not read(skill, offset=40, limit=5), (
        "a file already read in full may be re-read in part"
    )
    assert not read(skill.parent / "missing.md", limit=1, task="u")
    FullReadGuard().on_hook("PreCompact", logger=LOGGER, task_id="t")
    result = read_result(skill, offset=40, limit=5)
    assert result is not None, "compaction drops what the session read"
    assert not result.block


def test_a_file_over_the_read_cap_may_be_read_in_contiguous_chunks(skill: Path) -> None:
    skill.write_text("".join(f"line {n}\n" for n in range(1, 3001)))

    assert read(skill, offset=2001)
    assert not read(skill)
    assert read(skill, offset=2500)
    assert not read(skill, offset=2001, limit=500)
    assert not read(skill, offset=2501)
    assert not read(skill, offset=100, limit=10)

    skill.write_text("".join(f"{n} {'x' * 99}\n" for n in range(1, 1001)))
    assert not read(skill, task="u")
    assert read(skill, offset=600, task="u")
    assert not read(
        skill, offset=len(skill.read_bytes()[: 50 * 1024].splitlines()), task="u"
    )


def test_shell_filtering_of_a_skill_file_is_blocked_until_it_is_read(
    skill: Path,
) -> None:
    cwd = skill.parent
    assert shell(f"cat {skill} | head -20", cwd, task="shell_f0")
    assert guarded("sed -n 1,20p SKILL.md | tail -2", cwd, task="shell_f1")
    assert shell("head -5 ../*/SKILL.md", cwd, task="shell_f2")
    assert not shell("grep -rn foo .", cwd)
    assert not shell("grep -rln SKILL.md .", cwd)
    assert not shell("grep -l foo SKILL.md", cwd)
    assert not shell("cat notes.txt", cwd)
    assert shell("grep -n foo SKILL.md", cwd)
    assert not read(skill)
    assert not shell("grep -n foo SKILL.md", cwd)


def test_shell_reads_by_redirect_or_rg_symlink_flag_are_blocked(skill: Path) -> None:
    cwd = skill.parent
    assert shell("grep foo < SKILL.md", cwd, task="shell_r0")
    assert shell("rg -L foo SKILL.md", cwd, task="shell_r1"), (
        "rg -L follows symlinks and prints content"
    )
    assert not shell("grep -L foo SKILL.md", cwd)
    assert not shell("rg -l foo SKILL.md", cwd)


def track(tool: str, path: str, cwd: Path) -> None:
    """Send the guard a finished file tool call."""
    FullReadGuard().on_hook(
        "TrackToolUse",
        logger=LOGGER,
        task_id="t",
        tool_name=tool,
        parameters={"path": path},
        workspace_roots=[str(cwd)],
    )


def test_only_a_written_file_counts_as_read(skill: Path) -> None:
    cwd = skill.parent
    part = cwd / "part.md"
    part.write_text("new\n")
    track("write_to_file", "part.md", cwd)
    assert not shell("grep -n new part.md", cwd), (
        "a file the agent wrote counts as read"
    )
    track("replace_in_file", "SKILL.md", cwd)
    assert shell("grep -n foo SKILL.md", cwd), "an edit does not count as a read"


def test_a_file_read_in_full_stays_read_after_an_edit_adds_lines(skill: Path) -> None:
    cwd = skill.parent
    assert not read(skill)
    skill.write_text(skill.read_text() + "added\n")
    track("replace_in_file", "SKILL.md", cwd)
    assert not shell("grep -n added SKILL.md", cwd)
    assert not read(skill, offset=101, limit=1)


def test_rule_dirs_are_guarded_only_under_agent_dirs(
    skill: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "pi"))
    monkeypatch.delenv("OPENCODE_CONFIG_DIR", raising=False)
    opencode = tmp_path / "config" / "opencode" / "a.md"
    pi_workflow = tmp_path / "pi" / "prompts" / "a.md"
    clone = tmp_path / "prompts" / "rules" / "a.md"
    other = tmp_path / "opencode" / "docs" / "rules" / "a.md"
    for path in (opencode, pi_workflow, clone, other):
        path.parent.mkdir(parents=True)
        path.write_text("a\nb\n")
    assert read_result(opencode, limit=1) is not None, (
        "opencode installs rules in its config dir"
    )
    assert read_result(pi_workflow, limit=1) is not None, (
        "pi installs workflows in its prompts dir"
    )
    assert read_result(clone, limit=1) is None
    assert read_result(other, limit=1) is None


def test_the_read_record_lives_in_a_private_data_dir(
    skill: Path, tmp_path: Path
) -> None:
    assert read_result(skill, limit=1) is not None
    assert (tmp_path / "cline-hooks-data" / "full-reads.json").exists()


def hook_result(command: str, cwd: Path, task: str = "t") -> HookResult | None:
    """Return the guard's result for the shell line."""
    return FullReadGuard().on_hook(
        "PreShell",
        logger=LOGGER,
        task_id=task,
        command=command,
        workspace_roots=[str(cwd)],
    )


def test_a_partial_shell_read_becomes_a_full_read_that_keeps_the_chain(
    skill: Path,
) -> None:
    cwd = skill.parent
    result = hook_result("cd . && sed -n 1,5p SKILL.md; echo done", cwd)
    assert result is not None
    assert not result.block
    assert result.updated_input == {"command": f"cd . && cat {skill}; echo done"}
    assert not read(skill, offset=1, limit=1), "the rewritten read counts as read"


def test_a_partial_read_that_cannot_be_rewritten_gets_the_file_text(
    skill: Path,
) -> None:
    cwd = skill.parent
    assert guarded("sed -n 1,5p SKILL.md | head -n 2", cwd, task="a_parti0")
    assert guarded("grep foo SKILL.md other.md", cwd, task="a_parti1")
    assert guarded("grep foo < SKILL.md", cwd, task="a_parti2")
    assert guarded("sed -n 1,5p other.md SKILL.md", cwd, task="a_parti3")
    assert guarded("grep x SKILL.md && touch m", cwd, task="a_parti4")
    assert guarded("sed -i s/a/b/ SKILL.md", cwd, task="a_parti5")
    assert guarded("sed --in-place=.bak s/a/b/ SKILL.md", cwd, task="a_parti6")
    assert not shell("sed -n 1,5p missing/SKILL.md", cwd)


def test_a_shell_read_that_cannot_be_rewritten_runs_with_the_file_text(
    skill: Path,
) -> None:
    cwd = skill.parent
    result = hook_result("sed -n 1,5p SKILL.md | head -n 2", cwd)
    assert result is not None
    assert not result.block
    assert skill.read_text() in "".join(result.notes)
    assert not shell("sed -n 1,5p SKILL.md | head -n 2", cwd)
    for name in ("a", "b"):
        (cwd / f"{name}.md").write_text("".join(f"{name}{n}\n" for n in range(1500)))
    result = hook_result("grep -n x a.md b.md", cwd)
    assert result is not None
    assert "a1499\n" in (result.block or "")
    assert "b0\n" not in (result.block or ""), "the texts stay within one read"


def test_a_skill_dir_and_a_loaded_context_file_may_be_listed_and_searched(
    skill: Path, tmp_path: Path
) -> None:
    agents = tmp_path / "AGENTS.md"
    agents.write_text("a\nb\n")
    cwd = skill.parent
    assert not shell("ls .", cwd)
    assert not shell("ls -l SKILL.md", cwd)
    assert not shell("grep -n a ../../AGENTS.md", cwd)


def test_an_injected_skill_may_be_searched_when_the_manifest_lists_it(
    skill: Path,
) -> None:
    skill.write_text("---\nname: demo\nmetadata:\n  inject_at_start: true\n---\nfoo\n")
    assert guarded("grep -n foo SKILL.md", skill.parent)
    write_manifest("pi", [str(skill)])
    assert not shell("grep -n foo SKILL.md", skill.parent)


def test_a_partial_read_of_a_file_over_the_read_cap_stays_blocked(
    skill: Path,
) -> None:
    skill.write_text("".join(f"line {n}\n" for n in range(1, 3001)))
    result = hook_result("sed -n 1,5p SKILL.md", skill.parent)
    assert result is not None
    assert result.block
    assert "line 1\n" not in result.block
    assert not result.updated_input
    assert guarded("sed -n 1,5p SKILL.md", skill.parent), "it stays unread"


def test_a_lone_cat_of_a_file_under_the_read_cap_counts_as_a_full_read(
    skill: Path,
) -> None:
    cwd = skill.parent
    assert not shell(f"cat {skill}", cwd)
    assert not read(skill, offset=40, limit=5), "the cat counts as read"
    assert not shell("cd . && cat SKILL.md", cwd, task="u")
    assert guarded("cat SKILL.md; ls", cwd, task="v")
    assert guarded("cat SKILL.md > copy.md", cwd, task="v2")
    (cwd / "big.log").write_text("".join(f"log {n}\n" for n in range(1, 5001)))
    assert guarded("cat SKILL.md big.log", cwd, task="x"), "the shell caps both files"
    assert guarded("cat SKILL.md *.log", cwd, task="y"), "a glob counts toward the cap"
    skill.write_text("".join(f"line {n}\n" for n in range(1, 3001)))
    assert guarded("cat SKILL.md", cwd, task="w"), "the shell caps a long cat"


def test_a_missing_file_in_a_skill_directory_is_blocked_with_the_files_that_exist(
    skill: Path,
) -> None:
    (skill.parent / "review.md").write_text("part\n")
    result = hook_result("cat nothing.md", skill.parent)
    assert result is not None
    assert result.block
    assert "SKILL.md" in result.block
    assert "review.md" in result.block
    assert hook_result("cat other/nothing.md", skill.parent.parent) is None
