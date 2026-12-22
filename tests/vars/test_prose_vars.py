"""Tests that prose variables are gone from templates and the text reads as before."""

from __future__ import annotations

from pathlib import Path
import re
from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.kiro import Kiro
import pytest
from support.frontends import new_frontend, render_text

from llm_prompts import frontends
from llm_prompts.install import CODEX_REVIEW_PROFILE

if TYPE_CHECKING:
    from fai_core import Frontend

_ROOT = Path(__file__).resolve().parents[2]
_PROMPTS = _ROOT / "src" / "llm_prompts" / "prompts"
_SHARED = _PROMPTS / "shared"

_REMOVED_VARIABLES = (
    "ACTION_NO_NARRATE",
    "PLAN_MODE",
    "ACT_MODE",
    "PLAN_MODE_RESPOND_TOOL",
    "TASK_PROGRESS",
    "CODEX_REVIEW_PROFILE",
)
_READ_OF_VARIABLE = re.compile(
    r"(\{\{|\{%)[^}]*(?<![\w.])(" + "|".join(_REMOVED_VARIABLES) + r")\b"
)

_PROSE_FILES = (
    "skills/todos/side-requests.md",
    "rules/mcp-usage.md",
    "rules/002-skill-usage.md",
    "rules/git-commits.md",
)
_SCOPED_FILES = (
    "rules/coding.md",
    "skills/ask-codex/SKILL.md",
    *_PROSE_FILES,
)
_NO_NARRATE_LINE = "Never narrate or describe what you are about to do - just do it."


def _render(relative: str, frontend: type[Frontend]) -> str:
    return render_text((_SHARED / relative).read_text(encoding="utf-8"), frontend)


@pytest.mark.real_prompts
def test_no_template_reads_a_removed_prose_variable() -> None:
    sources = [path for path in _PROMPTS.rglob("*") if path.is_file()]
    assert sources
    readers = []
    for path in sources:
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if _READ_OF_VARIABLE.search(text):
            readers.append(str(path.relative_to(_PROMPTS)))
    assert readers == []


@pytest.mark.real_prompts
@pytest.mark.parametrize("name", sorted(frontends.names()))
def test_coding_rule_tells_every_frontend_not_to_narrate(name: str) -> None:
    assert _NO_NARRATE_LINE in _render("rules/coding.md", frontends.get(name))


@pytest.mark.real_prompts
def test_prose_rules_keep_their_claude_code_wording() -> None:
    rendered = "\n".join(_render(path, ClaudeCode) for path in _PROSE_FILES)
    for phrase in ("task progress", "PLAN MODE", "ACT MODE", "present any plan"):
        assert phrase in rendered


@pytest.mark.real_prompts
def test_ask_codex_commands_name_the_review_profile() -> None:
    rendered = _render("skills/ask-codex/SKILL.md", ClaudeCode)
    commands = [line for line in rendered.splitlines() if "codex exec -p" in line]
    assert commands
    for line in commands:
        assert f"codex exec -p {CODEX_REVIEW_PROFILE} " in line


@pytest.mark.real_prompts
@pytest.mark.parametrize("path", _SCOPED_FILES)
def test_renamed_kiro_copy_renders_like_kiro(
    monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    copy = new_frontend(monkeypatch, like=Kiro)
    renamed = _render(path, copy).replace(copy.display_name, Kiro.display_name)
    assert renamed.replace(copy.name, Kiro.name) == _render(path, Kiro)
