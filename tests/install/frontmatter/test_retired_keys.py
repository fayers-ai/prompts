"""Tests for the retired frontmatter keys an overlay may still use."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.kiro import Kiro
from fai_core.definitions.ai.frontends.pi import Pi
import pytest

from llm_prompts.install import (
    _expand_agent_variants,
    _validate_rule_conditions,
    main as install_main,
)

if TYPE_CHECKING:
    from pathlib import Path

    from fai_core import Frontend

pytestmark = pytest.mark.usefixtures("bare_tree")

_CLAUDE_KEY = ClaudeCode.name.replace("-", "_")


def _write(path: Path, frontmatter: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{frontmatter}\n---\n\n# Old rule\n", encoding="utf-8")
    return path


def _install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, frontend: type[Frontend]
) -> dict[str, str]:
    """Install the overlay in ``tmp_path`` and return the Markdown files by name."""
    home = tmp_path / frontend.name / "home"
    home.mkdir(parents=True)
    monkeypatch.setattr("llm_prompts.install.Path.home", lambda: home)
    monkeypatch.setattr("llm_prompts.install.shutil.which", lambda *_a, **_k: None)
    monkeypatch.setattr(
        "llm_prompts.install._discover_overlay_paths",
        lambda **_k: [tmp_path / "overlay"],
    )
    monkeypatch.setattr(
        "llm_prompts.render.manifest.manifest_path",
        lambda: tmp_path / frontend.name / "installed.json",
    )
    install_main([frontend.name])
    return {p.name: p.read_text(encoding="utf-8") for p in home.rglob("*.md")}


@pytest.mark.parametrize(
    ("frontmatter", "expected"),
    [
        (f"targets: {Codex.name}, {Kiro.name}", {Codex, Kiro}),
        (f"exclude_targets: {Codex.name}", {ClaudeCode, Kiro}),
        (f"load_when: env:ACME_UNSET\n{Kiro.name}_load_when: []", {Kiro}),
        (f"{_CLAUDE_KEY}_load_when: env:ACME_UNSET", {Codex, Kiro}),
    ],
)
def test_overlay_rule_installs_only_where_its_retired_gate_allows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    frontmatter: str,
    expected: set[type[Frontend]],
) -> None:
    monkeypatch.delenv("ACME_UNSET", raising=False)
    _write(tmp_path / "overlay/shared/rules/old.md", frontmatter)

    for frontend in (ClaudeCode, Codex, Kiro):
        texts = _install(tmp_path, monkeypatch, frontend).values()
        warned = capsys.readouterr().err

        assert any("# Old rule" in text for text in texts) == (frontend in expected)
        assert warned.count("deprecated frontmatter") == 1
        assert "load_when: has:" in warned


def test_overlay_rule_paths_key_scopes_only_the_frontend_it_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(tmp_path / "overlay/shared/rules/old.md", f'{_CLAUDE_KEY}_paths: "**/*.sh"')

    claude = _install(tmp_path, monkeypatch, ClaudeCode)
    warned = capsys.readouterr().err
    kiro = _install(tmp_path, monkeypatch, Kiro)

    assert "**/*.sh" in claude["old.md"]
    assert kiro["old.md"].endswith("# Old rule\n")
    assert kiro["old.md"].count("---") in {0, 2}
    assert "**/*.sh" not in kiro["old.md"]
    assert "install_paths" in warned


def test_overlay_rule_kiro_keys_set_its_inclusion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rules = tmp_path / "overlay/shared/rules"
    _write(rules / "manual.md", f"{Kiro.name}_inclusion: manual")
    _write(
        rules / "match.md",
        f"{Kiro.name}_inclusion: fileMatch\n{Kiro.name}_file_match_pattern: '**/*.sh'",
    )

    installed = _install(tmp_path, monkeypatch, Kiro)

    assert "inclusion: manual" in installed["manual.md"]
    assert "inclusion: fileMatch" in installed["match.md"]
    assert "**/*.sh" in installed["match.md"]


def test_overlay_rule_installs_where_no_session_can_check_its_condition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(tmp_path / "overlay/shared/rules/old.md", "load_when: cwd:~/acme")

    installed = _install(tmp_path, monkeypatch, ClaudeCode)

    assert any("# Old rule" in text for text in installed.values())


def test_each_overlay_file_with_a_removed_template_name_warns_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    shared = tmp_path / "overlay/shared"
    texts = {
        "rules/tool.md": "Use {{TOOL_SHELL}} and {{RULE_FILES}}.",
        "rules/call.md": "{% if has_work_tool() %}\nWork.\n{% endif %}",
        "skills/acme/part.md": "Run {{ACME_COMMAND}}.",
        "rules/fine.md": "Set {{alias}} on {{AGENT}}.",
        "vars.json": '{"AGENT": "acme", "ACME_COMMAND": "acme"}',
    }
    for name, text in texts.items():
        (shared / name).parent.mkdir(parents=True, exist_ok=True)
        (shared / name).write_text(text + "\n", encoding="utf-8")

    _install(tmp_path, monkeypatch, ClaudeCode)

    lines = [
        line
        for line in capsys.readouterr().err.splitlines()
        if "no longer defined" in line or "no longer read" in line
    ]
    warned = {n: [s for s in lines if str(shared / n) in s] for n in texts}
    assert {n: len(found) for n, found in warned.items()} == {
        n: int(n != "rules/fine.md") for n in texts
    }
    assert "RULE_FILES, TOOL_SHELL" in warned["rules/tool.md"][0]
    assert "has_work_tool" in warned["rules/call.md"][0]
    assert "ACME_COMMAND" in warned["skills/acme/part.md"][0]


def test_agent_variants_key_applies_only_to_the_frontend_it_names(
    tmp_path: Path,
) -> None:
    src = _write(
        tmp_path / "scout.md",
        "name: scout\ndescription: Scouts.\ngenerate_variants: sonnet-low\n"
        f"{Pi.name}_extra_variants: terra-low",
    )

    def generated(target: str) -> set[str]:
        variants = _expand_agent_variants(
            src, lambda alias: f"acme/{alias}", {"AGENT": target}, target
        )
        return {name for name, _ in variants}

    assert generated(Pi.name) == {"scout-sonnet-low.md", "scout-terra-low.md"}
    assert generated(ClaudeCode.name) == {"scout-sonnet-low.md"}


@pytest.mark.parametrize(
    ("key", "replacement"),
    [
        ("targets", "load_when: has:"),
        (f"{Pi.name}_load_when", "load_when: has:"),
        (f"{_CLAUDE_KEY}_paths", "install_paths"),
        (f"{Pi.name}_extra_variants", "use extra_variants"),
        (f"{Pi.name}_skills", "subagent_skills"),
    ],
)
def test_a_core_source_with_a_retired_key_is_rejected(
    tmp_path: Path, key: str, replacement: str
) -> None:
    _write(tmp_path / "shared/agents/old.md", f"{key}: x")

    with pytest.raises(ValueError, match=rf"old\.md: {key} is no longer") as error:
        _validate_rule_conditions(tmp_path, [])

    assert replacement in str(error.value)
