"""Tests for Jinja rendering of prompt templates."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from importlib.metadata import EntryPoint
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import patch

import pytest
from cline_hooks.plugins.file_structure import MAX_FILES_PER_FOLDER
from jinja2 import TemplateSyntaxError

from fai_core import Frontend, FrontendCapability, InstallKind, ToolRole
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.pi import Pi
from llm_prompts import frontends, install
from llm_prompts.render.placeholder.unreplaced import find_unreplaced_variables
from llm_prompts.render.template import (
    _JINJA_ENV,
    _read_text,
    load_vars,
    substitute_variables,
)
from llm_prompts.tools import repos
from llm_prompts.tools.setup import config_path

NEW_FRONTEND = "futurefront"


def _register_new_frontend(
    monkeypatch: pytest.MonkeyPatch, **declared: object
) -> type[Frontend]:
    """Register a frontend only an overlay would define, shaped like Claude Code."""
    shipped = frontends.load()
    new = type(
        "FutureFront",
        (Frontend,),
        {
            "name": NEW_FRONTEND,
            "install_paths": ClaudeCode.install_paths,
            "formats": ClaudeCode.formats,
            "display_name": "Future Front",
            "rules_label": "AGENTS.md",
            "capabilities": frozenset(),
            "native_tools": {},
            **declared,
        },
    )
    monkeypatch.setattr(frontends, "load", lambda: {**shipped, NEW_FRONTEND: new})
    return new


BRANCHED = (
    "before\n"
    '{% if AGENT == "pi" %}\n'
    "pi line\n"
    "{% else %}\n"
    "other line\n"
    "{% endif %}\n"
    "after\n"
)


class TestSubstituteVariables:
    @pytest.mark.parametrize(
        ("agent", "branch"), [("pi", "pi line"), ("claude-code", "other line")]
    )
    def test_block_tags_on_own_lines_leave_no_blank_lines(
        self, agent: str, branch: str
    ) -> None:
        assert (
            substitute_variables(BRANCHED, {"AGENT": agent})
            == f"before\n{branch}\nafter\n"
        )

    def test_unknown_variable_stays_literal_and_is_reported(self) -> None:
        output = substitute_variables(
            "Use {{KNOWN}} and {{MISSING}}.\n{% if MISSING %}\nset\n{% endif %}\n",
            {"KNOWN": "x"},
        )

        assert output == "Use x and {{MISSING}}.\n"
        assert find_unreplaced_variables(output) == ["MISSING"]

    @pytest.mark.parametrize(("path", "expected"), [("/bin/tool", "yes\n"), (None, "")])
    def test_has_command_branches_on_path_lookup(
        self, monkeypatch: pytest.MonkeyPatch, path: str | None, expected: str
    ) -> None:
        monkeypatch.setattr("llm_prompts.render.template.shutil.which", lambda _: path)

        assert (
            substitute_variables('{% if has_command("tool") %}\nyes\n{% endif %}\n', {})
            == expected
        )

    @pytest.mark.parametrize(("env", "expected"), [({"FLAG": "1"}, "yes\n"), ({}, "")])
    def test_env_set_branches_on_the_env_var(
        self, tmp_path: Path, env: dict[str, str], expected: str
    ) -> None:
        template = '{% if env_set("FLAG") %}\nyes\n{% endif %}\n'
        with (
            patch.dict("os.environ", env, clear=True),
            patch.object(Path, "home", return_value=tmp_path),
        ):
            assert substitute_variables(template, {}) == expected

    @pytest.mark.parametrize("agent", frontends.names())
    def test_has_branches_on_the_rendering_frontends_capability(
        self, agent: str
    ) -> None:
        template = "{% if has(FrontendCapability.ROLE_BUNDLES) %}\nyes\n{% endif %}\n"
        expected = (
            "yes\n" if frontends.get(agent).has(FrontendCapability.ROLE_BUNDLES) else ""
        )

        assert substitute_variables(template, {"AGENT": agent}) == expected

    @pytest.mark.parametrize("agent", frontends.names())
    def test_has_branches_on_whether_the_frontend_installs_agents(
        self, agent: str
    ) -> None:
        template = "{% if has(InstallKind.AGENTS) %}\nyes\n{% endif %}\n"
        expected = "yes\n" if frontends.get(agent).supports(InstallKind.AGENTS) else ""

        assert substitute_variables(template, {"AGENT": agent}) == expected

    @pytest.mark.parametrize("agent", frontends.names())
    @pytest.mark.parametrize(
        ("capability", "path", "marker"),
        [
            (
                FrontendCapability.DEFERRED_TOOL_LOADING,
                "rules/mcp-usage.md",
                "`ToolSearch` call",
            ),
            (
                FrontendCapability.BACKGROUND_SESSIONS,
                "rules/002-skill-usage.md",
                "## Background sessions",
            ),
            (
                FrontendCapability.AGENT_MESSAGING,
                "skills/pickup/SKILL.md",
                "`SendMessage` to the sender",
            ),
            (
                FrontendCapability.AGENT_MESSAGING,
                "skills/handoff/live.md",
                "`SendMessage`, not `herdr agent prompt`",
            ),
            (
                FrontendCapability.AGENT_MESSAGING,
                "includes/team-start.md",
                "first `SendMessage` the lead one short report",
            ),
        ],
    )
    def test_shared_prompt_text_follows_capability(
        self,
        monkeypatch: pytest.MonkeyPatch,
        agent: str,
        capability: FrontendCapability,
        path: str,
        marker: str,
    ) -> None:
        monkeypatch.setattr(
            "llm_prompts.render.template.shutil.which", lambda _: "/bin/tool"
        )
        source = (
            Path(__file__).parent.parent / "src/llm_prompts/prompts/shared" / path
        ).read_text()
        present = marker in substitute_variables(source, {"AGENT": agent})

        assert present is frontends.get(agent).has(capability)

    @pytest.mark.parametrize(
        ("agent", "mods", "expected"),
        [
            (Pi.name, False, "yes\n"),
            (ClaudeCode.name, True, "yes\n"),
            (ClaudeCode.name, False, ""),
            (Codex.name, True, ""),
        ],
    )
    def test_has_work_tool_holds_for_pi_and_claude_code_with_mods(
        self, agent: str, mods: bool, expected: str
    ) -> None:
        template = "{% if has_work_tool() %}\nyes\n{% endif %}\n"

        with patch("llm_prompts.config.settings.configured", return_value=mods):
            assert substitute_variables(template, {"AGENT": agent}) == expected

    def test_max_files_per_folder_reads_the_file_structure_limit(self) -> None:
        assert substitute_variables("{{ max_files_per_folder }}", {}) == str(
            MAX_FILES_PER_FOLDER
        )

    def test_repo_urls_read_the_registry(self) -> None:
        assert (
            substitute_variables(
                '{{ repo_url("mcp-memory") }} {{ ci_url() }} {{ ci_repo }}', {}
            )
            == "https://github.com/fayers-ai/memory"
            " https://github.com/fayers-ai/ci fayers-ai/ci"
        )

    @pytest.mark.real_prompts
    def test_shipped_lists_core_tools_pi_packages_and_overlay_additions(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        overlay = tmp_path / "prompts"
        (overlay / "pi").mkdir(parents=True)
        (overlay / "pi" / "settings.json").write_text(
            json.dumps({"packages": ["npm:@acme/pi-extra@1.0.0"]}), encoding="utf-8"
        )
        scripts = [EntryPoint("acme-mcp", "acme_prompts.mcp:main", "console_scripts")]
        dist = SimpleNamespace(name="acme-prompts", entry_points=scripts)
        point = SimpleNamespace(name="acme", value="acme_prompts", dist=dist)
        monkeypatch.setattr(
            "llm_prompts.render.shipped.entry_points", lambda **_: [point]
        )
        core = install.prompts_dir
        monkeypatch.setattr(
            "llm_prompts.install.prompts_dir",
            lambda module: overlay if module == point.value else core(module),
        )

        names = substitute_variables('{{ shipped() | join(",") }}', {}).split(",")

        overlay_names = {"@acme/pi-extra", "acme", "acme-prompts", "acme-mcp"}
        assert {*repos.TOOLS, "pi-ask-user", *overlay_names} <= {*names}

    def test_review_instructions_copy_states_the_file_structure_limit(self) -> None:
        instructions = (
            Path(__file__).resolve().parents[1]
            / ".github/instructions/review.instructions.md"
        ).read_text(encoding="utf-8")

        assert (
            f"folder from {MAX_FILES_PER_FOLDER - 1} to {MAX_FILES_PER_FOLDER} files"
            in instructions
        ), f"Update .github/instructions/review.instructions.md in {repos.CI_REPO}."

    @pytest.mark.parametrize(
        ("config", "expected"), [("", ""), ("[output]\nno_yap = true\n", "on\n")]
    )
    def test_setting_branches_on_the_config_file(
        self, config: str, expected: str
    ) -> None:
        config_path().parent.mkdir(parents=True, exist_ok=True)
        config_path().write_text(config, encoding="utf-8")

        assert (
            substitute_variables(
                '{% if setting("output.no_yap") %}\non\n{% endif %}\n', {}
            )
            == expected
        )

    def test_syntax_error_raises(self) -> None:
        with pytest.raises(TemplateSyntaxError):
            substitute_variables("{% if AGENT %}unclosed\n", {"AGENT": "pi"})


class TestRenderFromCore:
    def test_overlay_frontend_renders_its_own_name_and_tools(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _register_new_frontend(
            monkeypatch,
            native_tools={ToolRole.SHELL: "run_it", ToolRole.READ: "peek"},
        )
        template = (
            "{{ frontend.display_name }}: "
            "{{ tool_name(ToolRole.SHELL) }}, {{ tool_name(ToolRole.READ) }}\n"
        )

        assert (
            substitute_variables(template, {"AGENT": NEW_FRONTEND})
            == "Future Front: run_it, peek\n"
        )

    def test_tool_name_for_a_role_the_frontend_lacks_names_both(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _register_new_frontend(
            monkeypatch,
            native_tools={ToolRole.SHELL: "run_it"},
        )

        with pytest.raises(LookupError, match=rf"(?s)(?=.*{NEW_FRONTEND})(?=.*SEARCH)"):
            substitute_variables(
                "{{ tool_name(ToolRole.SEARCH) }}\n", {"AGENT": NEW_FRONTEND}
            )

    @pytest.mark.parametrize(
        "case",
        [
            ({FrontendCapability.CODE_MODE}, None, {}, "yes\n"),
            ({FrontendCapability.CODE_MODE}, "FUTURE_CODE_MODE", {}, ""),
            (
                {FrontendCapability.CODE_MODE},
                "FUTURE_CODE_MODE",
                {"FUTURE_CODE_MODE": "1"},
                "yes\n",
            ),
            (set(), None, {}, ""),
        ],
    )
    def test_code_mode_follows_the_capability_and_its_switch(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        case: tuple[set[FrontendCapability], str | None, dict[str, str], str],
    ) -> None:
        capabilities, code_mode_env, env, expected = case
        _register_new_frontend(
            monkeypatch,
            capabilities=frozenset(capabilities),
            code_mode_env=code_mode_env,
        )
        template = "{% if code_mode() %}\nyes\n{% endif %}\n"
        with (
            patch.dict("os.environ", env, clear=True),
            patch.object(Path, "home", return_value=tmp_path),
        ):
            assert substitute_variables(template, {"AGENT": NEW_FRONTEND}) == expected


class TestReadText:
    def test_unchanged_file_is_read_once_and_changed_file_is_reread(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "file.txt"
        path.write_text("one", encoding="utf-8")
        original = Path.read_text

        with patch.object(
            Path, "read_text", autospec=True, side_effect=original
        ) as read_text:
            assert (_read_text(path), _read_text(path)) == ("one", "one")
            path.write_text("three", encoding="utf-8")
            assert _read_text(path) == "three"

        assert read_text.call_count == 2


class TestSubstituteVariablesCache:
    def test_same_content_is_compiled_once(self) -> None:
        with patch.object(
            _JINJA_ENV, "from_string", wraps=_JINJA_ENV.from_string
        ) as from_string:
            substitute_variables("cache probe {{A}}", {"A": "1"})
            substitute_variables("cache probe {{A}}", {"A": "2"})

        assert from_string.call_count == 1


class TestLoadVars:
    def test_target_values_override_shared(self, tmp_path: Path) -> None:
        (tmp_path / "shared").mkdir()
        (tmp_path / "shared" / "vars.json").write_text(
            json.dumps({"A": "shared", "B": "shared"}), encoding="utf-8"
        )
        (tmp_path / "plain").mkdir()
        target = tmp_path / "plain" / "vars.json"
        target.write_text(json.dumps({"B": "plain"}), encoding="utf-8")

        assert load_vars(target) == {"A": "shared", "B": "plain"}

    def test_missing_shared_file_is_fine(self, tmp_path: Path) -> None:
        (tmp_path / "plain").mkdir()
        target = tmp_path / "plain" / "vars.json"
        target.write_text(json.dumps({"B": "plain"}), encoding="utf-8")

        assert load_vars(target) == {"B": "plain"}


class TestSharedSourcesResolveToolVariables:
    PROMPTS = Path(__file__).parent.parent / "src/llm_prompts/prompts"
    PLACEHOLDER = re.compile(r"\{\{\s*(TOOL_[A-Z_]+)\s*\}\}")

    TARGET_VARS: ClassVar[list[Path]] = sorted(
        path for path in PROMPTS.glob("*/vars.json") if path.parent.name != "shared"
    )

    @pytest.mark.parametrize("target_vars", TARGET_VARS, ids=lambda p: p.parent.name)
    def test_every_tool_placeholder_in_shared_sources_is_defined(
        self, target_vars: Path
    ) -> None:
        used = {
            name
            for source in (self.PROMPTS / "shared").rglob("*.md")
            for name in self.PLACEHOLDER.findall(source.read_text(encoding="utf-8"))
        }

        assert used <= load_vars(target_vars).keys()


class TestSourcesUseToolVariables:
    DELEGATION = Path(__file__).parent.parent / (
        "src/llm_prompts/prompts/shared/rules/delegation.md"
    )

    @pytest.mark.parametrize(
        ("agent", "present", "absent"),
        [
            ("claude-code", "`Agent`", "continue_agent"),
        ],
    )
    def test_delegation_rule_tool_names(
        self, agent: str, present: str, absent: str
    ) -> None:
        variables = {
            **load_vars(self.DELEGATION.parents[2] / agent / "vars.json"),
            "AGENT": agent,
        }

        output = substitute_variables(
            self.DELEGATION.read_text(encoding="utf-8"), variables
        )

        assert present in output
        assert absent not in output


@pytest.mark.real_prompts
class TestDelegationModelOptionsArePiOnly:
    SHARED = Path(__file__).parent.parent / "src/llm_prompts/prompts/shared"
    SOURCES = ("rules/delegation.md", "agents/reasoner.md")
    PI_OPTIONS = ("`opus`", "`sonnet`", "`haiku`")
    GPT_NAMES = re.compile(r"`(sol|terra|luna)`")

    def _render(self, source: str, agent: str) -> str:
        variables = {
            **load_vars(self.SHARED.parent / agent / "vars.json"),
            "AGENT": agent,
        }
        return substitute_variables(
            (self.SHARED / source).read_text(encoding="utf-8"), variables
        )

    @pytest.mark.parametrize("agent", ["claude-code", "kiro"])
    @pytest.mark.parametrize("source", SOURCES)
    def test_non_pi_targets_name_no_gpt_models(self, agent: str, source: str) -> None:
        output = self._render(source, agent)

        assert not self.GPT_NAMES.search(output)

    def test_claude_code_delegation_keeps_claude_tiers(self) -> None:
        output = self._render("rules/delegation.md", "claude-code")

        assert all(tier in output for tier in ("**Opus**", "**Sonnet**", "**Haiku**"))

    def test_pi_delegation_names_a_model_per_job(self) -> None:
        output = self._render("rules/delegation.md", "pi")

        assert all(option in output for option in self.PI_OPTIONS)

    @pytest.mark.parametrize("source", SOURCES)
    def test_pi_names_no_gpt_models(self, source: str) -> None:
        assert not self.GPT_NAMES.search(self._render(source, "pi"))


class TestReloadRuleIsPiOnly:
    SHARED = Path(__file__).parent.parent / "src/llm_prompts/prompts/shared"
    SOURCE = "rules/000-rule-sources.md"
    RELOAD = "`/reload`"

    def _render(self, agent: str) -> str:
        variables = {
            **load_vars(self.SHARED.parent / agent / "vars.json"),
            "AGENT": agent,
        }
        return substitute_variables(
            (self.SHARED / self.SOURCE).read_text(encoding="utf-8"), variables
        )

    def test_pi_tells_user_to_reload(self) -> None:
        assert self.RELOAD in self._render("pi")

    @pytest.mark.parametrize("agent", ["claude-code", "kiro"])
    def test_other_targets_do_not_mention_reload(self, agent: str) -> None:
        assert self.RELOAD not in self._render(agent)


class TestPlanningRuleLinesAreClaudeCodeOnly:
    SHARED = Path(__file__).parent.parent / "src/llm_prompts/prompts/shared"
    CLAUDE_CODE_LINES = (
        (
            "skills/refine-plan/plan.md",
            "MUST NOT skip the agent phase and plan in your head.",
        ),
        ("rules/planning.md", "MUST NOT assume a broad mandate from a narrow request."),
    )

    def _render(self, source: str, agent: str) -> str:
        variables = {
            **load_vars(self.SHARED.parent / agent / "vars.json"),
            "AGENT": agent,
        }
        return substitute_variables(
            (self.SHARED / source).read_text(encoding="utf-8"), variables
        )

    @pytest.mark.parametrize(("source", "line"), CLAUDE_CODE_LINES)
    def test_claude_code_planning_keeps_line(self, source: str, line: str) -> None:
        assert line in self._render(source, "claude-code")

    @pytest.mark.parametrize(("source", "line"), CLAUDE_CODE_LINES)
    def test_pi_planning_drops_line(self, source: str, line: str) -> None:
        assert line not in self._render(source, "pi")


class TestPendingAsksRestateRuleIsPiCut:
    PROMPTS = Path(__file__).parent.parent / "src/llm_prompts/prompts"
    PIN = "MUST pin each pending ask"

    def _render(self, agent: str) -> str:
        variables = {
            **load_vars(self.PROMPTS / agent / "vars.json"),
            "AGENT": agent,
        }
        return substitute_variables(
            (self.PROMPTS / "shared/rules/main-replies.md").read_text(encoding="utf-8"),
            variables,
        )

    def test_pi_pins_asks_instead_of_restating_them(self) -> None:
        rendered = self._render("pi")
        assert self.PIN in rendered
        assert "restate EVERY" not in rendered
        assert "actionable by the user when pinned" in " ".join(rendered.split())

    def test_other_targets_keep_the_restate_rule_the_extension_injects(self) -> None:
        extension = (self.PROMPTS / "pi/extensions/pending-asks.ts").read_text(
            encoding="utf-8"
        )
        restate = re.search(r"RESTATE_RULE = `(.*)`;", extension)
        assert restate
        rendered = self._render("claude-code")
        assert restate.group(1) in " ".join(rendered.split())
        assert self.PIN not in rendered


class TestStartUpStepsAreHookDriven:
    SHARED = Path(__file__).parent.parent / "src/llm_prompts/prompts/shared"

    @pytest.mark.parametrize(
        ("agent", "kept"), [("claude-code", False), ("pi", False), ("kiro", True)]
    )
    def test_only_legacy_agents_keep_the_start_up_instructions(
        self, agent: str, kept: bool
    ) -> None:
        def render(source: str) -> str:
            text = (self.SHARED / source).read_text(encoding="utf-8")
            return substitute_variables(text, {"AGENT": agent})

        assert ("first tool call" in render("rules/002-skill-usage.md")) is kept


class TestPromptRootLoader:
    @pytest.fixture
    def roots(self, tmp_path: Path) -> Iterator[tuple[Path, Path]]:
        core, overlay = tmp_path / "core", tmp_path / "overlay"
        for root in (core, overlay):
            (root / "shared").mkdir(parents=True)
        (core / "shared" / "base.md").write_text(
            "head\n{% block body %}core body\n{% endblock %}tail\n"
        )
        (core / "shared" / "part.md").write_text("core part\n")
        with (
            patch("llm_prompts.install.prompts_dir", return_value=core),
            patch(
                "llm_prompts.install._discover_overlay_paths", return_value=[overlay]
            ),
        ):
            yield core, overlay

    def test_include_resolves_in_core(self, roots: tuple[Path, Path]) -> None:
        assert substitute_variables('{% include "shared/part.md" %}', {}) == (
            "core part\n"
        )

    def test_overlay_overrides_core_include(self, roots: tuple[Path, Path]) -> None:
        (roots[1] / "shared" / "part.md").write_text("overlay part\n")
        assert substitute_variables('{% include "shared/part.md" %}', {}) == (
            "overlay part\n"
        )

    def test_overlay_extends_core_file_of_same_name(
        self, roots: tuple[Path, Path]
    ) -> None:
        source = (
            '{% extends "core:shared/base.md" %}\n'
            "{% block body %}overlay body\n{% endblock %}\n"
        )
        (roots[1] / "shared" / "base.md").write_text(source)
        assert substitute_variables(source, {}) == "head\noverlay body\ntail\n"

    def test_macro_import_resolves(self, roots: tuple[Path, Path]) -> None:
        (roots[0] / "shared" / "macros.md").write_text(
            "{% macro twice(x) %}{{ x }}{{ x }}{% endmacro %}"
        )
        source = '{% from "shared/macros.md" import twice %}{{ twice("a") }}'
        assert substitute_variables(source, {}) == "aa"


class TestIssueSourceWatch:
    """The lead's watch guidance names the configured issue sources."""

    WATCH_MD = (
        Path(install.__file__).parent.parent / "prompts/shared/skills/lead/watch.md"
    )

    def _render(self, config: str) -> str:
        config_path().parent.mkdir(parents=True, exist_ok=True)
        config_path().write_text(config, encoding="utf-8")
        return substitute_variables(
            self.WATCH_MD.read_text(encoding="utf-8"), {"AGENT": ClaudeCode.name}
        )

    def test_configured_sources_get_one_follow_watch(self) -> None:
        text = self._render('[work]\nissue_sources = ["acme/app", "acme/lib"]\n')

        assert (
            "`fai-prompts watch gh-issue --follow --until update"
            " --repo acme/app --repo acme/lib`" in text
        )

    @pytest.mark.parametrize(("mods", "linked"), [(True, True), (False, False)])
    def test_linked_pr_text_follows_the_work_tool(
        self, mods: bool, linked: bool
    ) -> None:
        source = self.WATCH_MD.read_text(encoding="utf-8")

        with patch(
            "llm_prompts.config.settings.configured",
            side_effect=lambda name: mods and name == "claude.mods",
        ):
            text = substitute_variables(source, {"AGENT": ClaudeCode.name})

        assert ("not linked to a work ask" in text) is linked
        assert ("A PR linked to a work ask needs no watch" in text) is linked
