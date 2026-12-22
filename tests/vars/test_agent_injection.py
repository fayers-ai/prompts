"""Tests that every render entry takes AGENT from the target frontend."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend

from llm_prompts import frontends
from llm_prompts.github.review.brief import VERDICT_FORMAT, brief
from llm_prompts.install import main as install_main
from llm_prompts.render.template import (
    render_template,
    run_cli as render_cli,
    substitute_template,
)
from llm_prompts.size.guard import CheckResult

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

_RULE = "---\ndescription: d\n---\n\nagent={{ AGENT }}\n"
_SKILL = "---\nname: agent-skill\ndescription: d\n---\n\nagent={{ AGENT }}\n"


@pytest.fixture
def template(tmp_path: Path) -> Path:
    path = tmp_path / "template.md"
    path.write_text("agent={{ AGENT }}\n", encoding="utf-8")
    return path


def test_substitute_template_renders_the_frontend_name(template: Path) -> None:
    assert f"agent={Pi.name}" in substitute_template(str(template), Pi.name)


def test_render_template_renders_each_target_its_own_name(template: Path) -> None:
    for name in frontends.names():
        assert f"agent={name}" in render_template(str(template), name)


def test_render_cli_prints_the_template_for_a_target(
    template: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert render_cli([str(template), Pi.name]) == 0
    assert f"agent={Pi.name}" in capsys.readouterr().out


def test_render_cli_accepts_a_new_frontend_as_a_target(
    monkeypatch: pytest.MonkeyPatch,
    template: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    copy = new_frontend(monkeypatch)

    assert render_cli([str(template), copy.name]) == 0
    assert f"agent={copy.name}" in capsys.readouterr().out


@pytest.fixture
def other_agent_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A prompts tree with rules and skills that name their agent."""
    tree = tmp_path / "prompts"
    files = {
        "shared/skills/ask-codex/SKILL.md": _SKILL.replace("agent-skill", "ask-codex"),
        f"{ClaudeCode.name}/rules/agent-rule.md": _RULE,
        "shared/rules/shared-rule.md": _RULE,
        "shared/skills/agent-skill/SKILL.md": _SKILL,
    }
    for relative, content in files.items():
        path = tree / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    for module in ("install", "size.guard", "cli"):
        monkeypatch.setattr(f"llm_prompts.{module}.prompts_dir", lambda _module: tree)
    monkeypatch.setattr(
        "llm_prompts.size.guard.check",
        lambda *args, **kwargs: CheckResult(True, [], [], ""),
    )
    monkeypatch.setattr("llm_prompts.install.clear_read_cache", lambda: None)
    monkeypatch.setattr(
        "llm_prompts.render.manifest.rendered_rules_dir",
        lambda *args, **kwargs: tmp_path / "rendered-cache",
    )
    return tree


@pytest.fixture
def home(tmp_path: Path) -> Iterator[Path]:
    home = tmp_path / "home"
    (home / ".codex").mkdir(parents=True)
    with (
        patch("llm_prompts.install.Path.home", return_value=home),
        patch("llm_prompts.install._discover_overlay_paths", return_value=[]),
        patch("llm_prompts.install._running_as_installed_tool", return_value=True),
    ):
        yield home


def test_install_renders_rules_and_skills_with_the_frontend_name(
    other_agent_tree: Path, home: Path
) -> None:
    install_main([ClaudeCode.name])

    rules = home / ".claude" / "rules" / "llm-prompts.md"
    skill = home / ".claude" / "skills" / "agent-skill" / "SKILL.md"
    assert f"agent={ClaudeCode.name}" in rules.read_text(encoding="utf-8")
    assert f"agent={ClaudeCode.name}" in skill.read_text(encoding="utf-8")


def test_install_renders_an_agent_specific_rule_with_the_frontend_name(
    other_agent_tree: Path, home: Path
) -> None:
    install_main([ClaudeCode.name])

    rules = home / ".claude" / "rules" / "llm-prompts.md"
    assert rules.read_text(encoding="utf-8").count(f"agent={ClaudeCode.name}") == 2


def test_brief_returns_loop_then_checks_then_verdict_format_with_no_vars_json(
    tmp_path: Path,
) -> None:
    skills = tmp_path / "prompts" / "shared" / "skills" / "pr-review"
    skills.mkdir(parents=True)
    (skills / "review-loop.md").write_text("LOOP-TEXT\n", encoding="utf-8")
    (skills / "SKILL.md").write_text(
        "# Skill\n\n## Rules\n\n- MUST CHECK-TEXT\n\n## Other\n", encoding="utf-8"
    )

    with patch(
        "llm_prompts.github.review.brief.prompts_dir", return_value=tmp_path / "prompts"
    ):
        text = brief(tmp_path / "checkout")

    assert (
        text.index("LOOP-TEXT")
        < text.index("MUST CHECK-TEXT")
        < text.index(VERDICT_FORMAT)
    )
