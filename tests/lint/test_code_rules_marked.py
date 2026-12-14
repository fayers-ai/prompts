"""Each rule in the code-rules skill says whether a tool checks it."""

from __future__ import annotations

from pathlib import Path
import re

_SKILL = (
    Path(__file__).parents[2]
    / "src/llm_prompts/prompts/shared/skills/code-rules/SKILL.md"
)
_MARK = re.compile(r"(Prose only\.|Tool: )")


def _unmarked(text: str) -> list[str]:
    bullets = [b for b in re.split(r"\n(?=- )", text) if b.startswith("- ")]
    return [b.splitlines()[0] for b in bullets if not _MARK.search(b)]


def test_unmarked_names_a_rule_with_no_mark() -> None:
    text = "- A. Prose only.\n- B. Tool: `just x`.\n- C no mark.\n  more\n"

    assert _unmarked(text) == ["- C no mark."]


def test_every_code_rule_is_marked() -> None:
    skill = _SKILL.read_text(encoding="utf-8").split("## Fixing")[0]
    scope = skill.split("## Judgment checks")[1]

    assert _unmarked(scope) == []
