from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from cline_hooks.core.protocol import set_protocol
from cline_hooks.core.vocabulary import CanonicalHook, CanonicalTool, PluginScope
from cline_hooks.frontends.antigravity.protocol import AntigravityProtocol
from cline_hooks.frontends.claude_code.protocol import ClaudeCodeProtocol
from cline_hooks.frontends.codex.protocol import CodexProtocol
from cline_hooks.frontends.kiro.protocol import KiroProtocol
from cline_hooks.frontends.pi.protocol import PiProtocol
from cline_hooks.state.track.skills import record_skill
import pytest

from llm_prompts.guards.tools.skill_guard import SkillGuardPlugin

UNSUPPORTED_SYNTAX = ["ls $((1+2))", "case x in a) ls;; esac", "ls a'${b' x}"]
SKILL_COMMANDS = {
    "git": [{"skill": "git-usage", "block": False}],
    "deploy": [{"skill": "deploy", "block": True}],
}


def write_skill_commands(skills_dir: Path, commands: object = SKILL_COMMANDS) -> Path:
    skills_dir.mkdir(parents=True, exist_ok=True)
    manifest = skills_dir / "skill-commands.json"
    manifest.write_text(json.dumps(commands))
    return manifest


@pytest.fixture
def skill_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path))
    set_protocol(PiProtocol())
    write_skill_commands(tmp_path / "skills")
    return tmp_path / "skills"


if TYPE_CHECKING:
    from cline_hooks.core.plugin import HookResult
    from cline_hooks.core.protocol import Protocol


def _pre_shell(command: str, agent_id: str | None = None) -> HookResult | None:
    return SkillGuardPlugin().on_hook(
        PluginScope.PRE_SHELL,
        logger=logging.getLogger("test"),
        command=command,
        task_id=f"t:{agent_id}" if agent_id else "t",
        agent_id=agent_id,
    )


@pytest.mark.parametrize("command", UNSUPPORTED_SYNTAX)
def test_allows_a_command_bashlex_cannot_parse(command: str) -> None:
    set_protocol(PiProtocol())
    assert _pre_shell(command) is None


@pytest.mark.usefixtures("skill_commands")
class TestSkillGuard:
    @pytest.mark.parametrize("agent_id", [None, "a1"])
    @pytest.mark.parametrize(
        "command",
        ["git status", "git -P log --oneline", "git diff && git rev-parse HEAD"],
    )
    def test_allows_read_only_git_for_everyone(
        self, command: str, agent_id: str | None
    ) -> None:
        assert _pre_shell(command, agent_id=agent_id) is None

    @pytest.mark.parametrize("agent_id", [None, "a1"])
    @pytest.mark.parametrize(
        "command", ["git status && git commit -m x", "git -C /x commit -m x"]
    )
    def test_blocks_other_git_for_everyone(
        self, command: str, agent_id: str | None
    ) -> None:
        result = _pre_shell(command, agent_id=agent_id)
        assert result is not None
        assert result.block is not None
        assert "git-usage" in result.block

    @pytest.mark.parametrize("agent_id", [None, "a1"])
    def test_allows_git_commit_after_the_skill(self, agent_id: str | None) -> None:
        record_skill(f"t:{agent_id}" if agent_id else "t", "git-usage")
        assert _pre_shell("git commit -m x", agent_id=agent_id) is None

    def test_allows_a_command_without_installed_skill_commands(
        self, skill_commands: Path
    ) -> None:
        (skill_commands / "skill-commands.json").unlink()
        assert _pre_shell("git commit -m x") is None


class TestSkillPathInBlock:
    def test_first_read_only_git_delivers_the_git_skill_so_a_later_commit_runs(
        self, skill_commands: Path
    ) -> None:
        skill = skill_commands / "git-usage" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("use git carefully")
        result = _pre_shell("git status")
        assert result is not None
        assert result.block is None
        assert result.skills is not None
        assert "use git carefully" in result.skills["git-usage"]
        assert _pre_shell("git status") is None
        assert _pre_shell("git commit --fixup=abc") is None

    def test_pi_blocks_the_command_with_the_installed_skill_text_until_read(
        self, skill_commands: Path
    ) -> None:
        skill = skill_commands / "git-usage" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("use git carefully")
        result = _pre_shell("git commit -m x")
        assert result is not None
        assert result.block is not None
        assert "`git-usage`" in result.block
        assert "use git carefully" in result.block
        assert _pre_shell("git commit -m x") is None

    def test_a_blocking_skill_blocks_with_the_skill_text_once(
        self, skill_commands: Path
    ) -> None:
        skill = skill_commands / "deploy" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("never pass -r")
        result = _pre_shell("deploy --all")
        assert result is not None
        assert result.block is not None
        assert "never pass -r" in result.block
        assert _pre_shell("deploy --all") is None

    def test_a_fork_reads_the_skill_for_itself(self, skill_commands: Path) -> None:
        skill = skill_commands / "git-usage" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("x")
        assert _pre_shell("git commit -m x") is not None
        assert _pre_shell("git commit -m x", agent_id="a1") is not None

    @pytest.mark.usefixtures("skill_commands")
    def test_pi_block_without_the_skill_file_keeps_the_plain_text(self) -> None:
        result = _pre_shell("git commit -m x")
        assert result is not None
        assert (
            result.block == "MUST use the `git-usage` skill before running this command"
        )

    def test_claude_attaches_the_home_skill_text(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setattr(Path, "home", classmethod(lambda _cls: tmp_path))
        write_skill_commands(tmp_path / ".claude" / "skills")
        skill = tmp_path / ".claude" / "skills" / "git-usage" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("claude skill text")
        set_protocol(ClaudeCodeProtocol())
        result = _pre_shell("git commit -m x")
        assert result is not None
        assert result.block is not None
        assert "claude skill text" in result.block

    @pytest.mark.parametrize(
        ("protocol", "skills"),
        [
            (KiroProtocol, ".kiro/skills"),
            (CodexProtocol, ".codex/skills"),
            (AntigravityProtocol, ".gemini/config/skills"),
        ],
    )
    def test_home_frontend_attaches_the_home_skill_text(
        self,
        protocol: type[Protocol],
        skills: str,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setattr(Path, "home", classmethod(lambda _cls: tmp_path))
        write_skill_commands(tmp_path / skills)
        skill = tmp_path / skills / "git-usage" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("home skill text")
        set_protocol(protocol())
        result = _pre_shell("git commit -m x")
        assert result is not None
        assert result.block is not None
        assert "home skill text" in result.block


@pytest.fixture
def pi_skills(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path))
    set_protocol(PiProtocol())
    for relative in (
        "git-usage/SKILL.md",
        "git-usage/tidy.md",
        "llm-prompts/setup.md",
        "llm-prompts/contribute.md",
        "llm-prompts/edit.md",
    ):
        skill_file = tmp_path / "skills" / relative
        skill_file.parent.mkdir(parents=True, exist_ok=True)
        skill_file.write_text("x")
    return write_skill_commands(tmp_path / "skills").parent


def _pre_edit(
    path: object, workspace_roots: list[str] | None = None
) -> HookResult | None:
    return SkillGuardPlugin().on_hook(
        CanonicalHook.PRE_TOOL_USE,
        logger=logging.getLogger("test"),
        task_id="t",
        tool_name=CanonicalTool.EDIT,
        parameters={"path": path},
        workspace_roots=workspace_roots or [],
    )


TIDY_REBASE = "GIT_SEQUENCE_EDITOR=: git rebase -i --autosquash main"


class TestSkillPartGuard:
    def test_tidy_rebase_runs_with_the_part_text_once(self, pi_skills: Path) -> None:
        record_skill("t", "git-usage")
        result = _pre_shell(TIDY_REBASE)
        assert result is not None
        assert result.block is None
        assert result.skills == {
            "git-usage/tidy.md": "REQUIRED: the `git-usage/tidy.md` skill:\n\nx"
        }
        assert _pre_shell(TIDY_REBASE) is None

    def test_blocks_with_every_missing_requirement(self, pi_skills: Path) -> None:
        result = _pre_shell(TIDY_REBASE)
        assert result is not None
        assert result.block is not None
        assert "`git-usage`" in result.block
        assert "`git-usage/tidy.md`" in result.block
        assert _pre_shell(TIDY_REBASE) is None

    def test_runs_with_the_part_text_once_the_skill_is_read(
        self, pi_skills: Path
    ) -> None:
        record_skill("t", "git-usage")
        result = _pre_shell(TIDY_REBASE)
        assert result is not None
        assert result.block is None
        assert list(result.skills) == ["git-usage/tidy.md"]

    def test_blocks_when_one_missing_requirement_is_not_installed(
        self, pi_skills: Path
    ) -> None:
        (pi_skills / "git-usage" / "SKILL.md").unlink()
        result = _pre_shell(TIDY_REBASE)
        assert result is not None
        assert result.block is not None
        assert result.block.startswith(
            "MUST use the `git-usage` skill and the `git-usage/tidy.md` skill part "
            "before running this command"
            f" - read {pi_skills / 'git-usage' / 'tidy.md'} first"
        )

    def test_tidy_rebase_needs_only_the_skill_when_the_part_is_not_installed(
        self, pi_skills: Path
    ) -> None:
        (pi_skills / "git-usage" / "tidy.md").unlink()
        record_skill("t", "git-usage")
        assert _pre_shell(TIDY_REBASE) is None

    def test_other_rebases_need_only_the_skill(self, pi_skills: Path) -> None:
        record_skill("t", "git-usage")
        assert _pre_shell("git rebase origin/main") is None

    @pytest.mark.parametrize(
        ("command", "part"),
        [
            ("fai-prompts setup", "setup.md"),
            ("HOME=/tmp/h fai-prompts install pi", "setup.md"),
            ("fai-prompts contribute sync", "contribute.md"),
        ],
    )
    def test_llm_prompts_commands_run_with_their_part(
        self, pi_skills: Path, command: str, part: str
    ) -> None:
        result = _pre_shell(command)
        assert result is not None
        assert result.block is None
        assert f"llm-prompts/{part}" in result.skills

    @pytest.mark.parametrize(
        "command", ["fai-prompts update", "fai-prompts contribute list"]
    )
    def test_routine_llm_prompts_commands_are_allowed(
        self, pi_skills: Path, command: str
    ) -> None:
        assert _pre_shell(command) is None

    @pytest.mark.parametrize(
        ("path", "part"),
        [
            ("src/llm_prompts/prompts/shared/rules/git.md", "edit.md"),
            ("/h/.config/llm-prompts/config.toml", "setup.md"),
        ],
    )
    def test_prompt_source_and_config_edits_run_with_their_part(
        self, pi_skills: Path, path: str, part: str
    ) -> None:
        result = _pre_edit(path)
        assert result is not None
        assert result.block is None
        assert result.skills == {
            f"llm-prompts/{part}": f"REQUIRED: the `llm-prompts/{part}` skill:\n\nx"
        }
        assert _pre_edit(path) is None

    @pytest.mark.parametrize(
        ("path", "cwd", "part"),
        [
            ("rules/example.md", "/src/llm_prompts/prompts/shared", "edit.md"),
            (
                "../skills/x/SKILL.md",
                "/src/llm_prompts/prompts/shared/rules",
                "edit.md",
            ),
            ("config.toml", "/h/.config/llm-prompts", "setup.md"),
        ],
    )
    def test_relative_edits_resolve_against_the_working_directory(
        self, pi_skills: Path, path: str, cwd: str, part: str
    ) -> None:
        result = _pre_edit(path, [cwd])
        assert result is not None
        assert f"llm-prompts/{part}" in result.skills

    def test_relative_edit_elsewhere_is_allowed(self, pi_skills: Path) -> None:
        assert _pre_edit("config.toml", ["/work/app"]) is None

    @pytest.mark.parametrize("path", [None, 5])
    def test_edit_without_a_string_path_is_allowed(
        self, pi_skills: Path, path: object
    ) -> None:
        assert _pre_edit(path) is None

    def test_other_edits_are_allowed(self, pi_skills: Path) -> None:
        assert _pre_edit("src/app/rules.py") is None
