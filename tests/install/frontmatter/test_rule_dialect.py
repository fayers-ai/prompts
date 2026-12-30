"""Tests for the generic rule frontmatter keys and each frontend's dialect."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.kiro import Kiro
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend
from support.install.core_tree import write_tree

from llm_prompts.install import (
    _linked_content,
    main as install_main,
)
from llm_prompts.size.collection import _skill_bytes

if TYPE_CHECKING:
    from pathlib import Path

    from fai_core import Frontend

pytestmark = pytest.mark.usefixtures("bare_tree")

_SHELL_RULE = "coding-shell.md"
_SOURCES_RULE = "000-rule-sources.md"
_SHELL_BLOCK = (
    "---\ninclusion: fileMatch\n"
    "fileMatchPattern: ['**/*.sh', '**/*.bash', '**/*.zsh']\n---\n"
)
_RULES = {
    _SHELL_RULE: (
        "---\n"
        "description: Shell-specific coding guidelines\n"
        "inclusion: fileMatch\n"
        "soft_paths: '**/*.sh, **/*.bash, **/*.zsh'\n"
        "roles: lead\n"
        "---\n"
        "\n"
        "# Shell coding guidelines\n"
    ),
    _SOURCES_RULE: (
        "---\n"
        "roles: lead\n"
        "paths: '**/prompts/**/*, **/.claude/rules/*.md, **/.claude/skills/**/*, "
        "**/llm-prompts/config.toml'\n"
        "inclusion: manual\n"
        "---\n"
        "\n"
        "# Rule Sources\n"
    ),
}


def _install(tmp_path: Path, frontend: type[Frontend]) -> Path:
    """Install synthetic shell and rule-sources rules into a fake home."""
    home = tmp_path / frontend.name / "home"
    home.mkdir(parents=True)
    overlay = tmp_path / "overlay"
    write_tree(overlay / "shared" / "rules", _RULES)
    with (
        patch(
            "llm_prompts.render.manifest.manifest_path",
            return_value=tmp_path / frontend.name / "installed.json",
        ),
        patch("llm_prompts.install.Path.home", return_value=home),
        patch("llm_prompts.install.shutil.which", return_value=None),
        patch("llm_prompts.install._discover_overlay_paths", return_value=[overlay]),
    ):
        install_main([frontend.name])
    return home


def _installed(home: Path, name: str) -> str:
    found = sorted(home.rglob(name))
    assert found, f"{name} was not installed under {home}"
    return found[0].read_text(encoding="utf-8")


def test_shell_rule_loads_on_shell_files_where_rules_match_softly(
    tmp_path: Path,
) -> None:
    home = _install(tmp_path, Kiro)

    assert _installed(home, _SHELL_RULE).startswith(_SHELL_BLOCK)


def test_rule_sources_rule_stays_manual(tmp_path: Path) -> None:
    text = _installed(_install(tmp_path, Kiro), _SOURCES_RULE)

    assert text.startswith("---\ninclusion: manual\n---\n")
    assert "fileMatchPattern" not in text


def test_shell_rule_is_joined_where_only_install_paths_scope_a_rule(
    tmp_path: Path,
) -> None:
    home = _install(tmp_path, ClaudeCode)

    assert ClaudeCode.rules_layout.joined_file is not None
    joined = _installed(home, ClaudeCode.rules_layout.joined_file)
    assert "# Shell coding guidelines" in joined
    assert not list(home.rglob(_SHELL_RULE))


@pytest.mark.parametrize("frontend", [Pi, Codex])
def test_frontend_without_a_dialect_gets_no_rule_frontmatter(
    tmp_path: Path, frontend: type[Frontend]
) -> None:
    home = _install(tmp_path, frontend)

    found = [
        f"{path}: {line}"
        for path in home.rglob("*.md")
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.startswith(("inclusion:", "fileMatchPattern:"))
    ]
    assert found == []


def test_new_frontend_with_a_dialect_gets_its_rule_frontmatter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    # A dialect is not JSON, so new_frontend cannot take it as an override.
    monkeypatch.setattr(copy, "rule_frontmatter", Kiro.rule_frontmatter)

    home = _install(tmp_path, copy)

    assert _installed(home, _SHELL_RULE).startswith(_SHELL_BLOCK)


def test_size_report_does_not_count_rule_keys_on_a_skill(tmp_path: Path) -> None:
    def measured(root: Path, keys: str) -> object:
        skill = root / "shared" / "skills" / "demo" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text(
            f"---\nname: demo\ndescription: A demo.\n{keys}---\n\nBody.\n",
            encoding="utf-8",
        )
        return _skill_bytes(root, [], Kiro.name)

    assert measured(tmp_path / "with", "inclusion: manual\n") == measured(
        tmp_path / "without", ""
    )


def test_a_frontends_own_rule_keeps_its_inclusion(tmp_path: Path) -> None:
    rule = tmp_path / Kiro.name / "rules" / "own.md"
    rule.parent.mkdir(parents=True)
    text = "---\ninclusion: manual\n---\n\n# Own\n"
    rule.write_text(text, encoding="utf-8")

    assert _linked_content(rule, Kiro.name) == text
