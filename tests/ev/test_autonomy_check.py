"""Tests for the eagle-vision autonomy check's blocker kinds."""

from __future__ import annotations

import re

from conftest import skill_script_path

AUTONOMY_CHECK = skill_script_path("eagle-vision", "autonomy-check.js")
JUDGE_RULES = AUTONOMY_CHECK.parents[2] / "includes" / "eagle-vision-judge-rules.md"


def test_judge_rules_and_answer_schema_list_the_same_blocker_kinds() -> None:
    """The judge rules and the answer schema list the same blocker kinds."""
    rules = JUDGE_RULES.read_text()
    rule_kinds = set(re.findall(r"^  - `([a-z-]+)` - ", rules, re.MULTILINE))
    enum = re.search(r"enum: \[(.*?)\]", AUTONOMY_CHECK.read_text())
    assert enum
    assert rule_kinds
    assert rule_kinds == set(re.findall(r"'([a-z-]+)'", enum.group(1)))
