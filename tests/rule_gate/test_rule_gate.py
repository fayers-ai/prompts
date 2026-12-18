"""Tests for `fai-prompts rule-gate`."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

from llm_prompts.cli import main
from llm_prompts.rule_gate import Case, Runner, load_cases, parse_reply, run_gate

if TYPE_CHECKING:
    from pathlib import Path

CASES = [
    Case("a", "input a", "yes"),
    Case("b", "input b", "no"),
]


def fake(replies: dict[tuple[str, int], str]) -> Runner:
    """Return a runner that answers per case input and call number."""
    calls: dict[str, int] = {}

    def run(rule: str, case_input: str) -> str:
        n = calls[case_input] = calls.get(case_input, 0) + 1
        return replies[case_input, n]

    return run


def test_agents_agree_and_match_expected_passes() -> None:
    report = run_gate(
        "rule",
        CASES,
        lambda rule, text: "VERDICT: yes" if text == "input a" else "VERDICT: no",
        agents=3,
    )
    assert report.passed
    assert report.disagreements == []


def test_agents_disagree_with_each_other_fails() -> None:
    runner = fake(
        {
            ("input a", 1): "VERDICT: yes",
            ("input a", 2): "VERDICT: no",
            ("input a", 3): "VERDICT: yes",
        }
        | {("input b", n): "VERDICT: no" for n in (1, 2, 3)}
    )
    report = run_gate("rule", CASES, runner, agents=3)
    assert not report.passed
    assert [d.case.id for d in report.disagreements] == ["a"]
    assert "a" in report.render()


def test_agents_agree_but_differ_from_expected_fails() -> None:
    report = run_gate("rule", CASES, lambda rule, text: "VERDICT: maybe", agents=2)
    assert not report.passed
    assert {d.case.id for d in report.disagreements} == {"a", "b"}
    assert "expected" in report.render()


def test_unclear_notes_are_listed_and_fail() -> None:
    report = run_gate(
        "rule",
        CASES[:1],
        lambda rule, text: "VERDICT: yes\nUNCLEAR: what does 'soon' mean?",
        agents=2,
    )
    assert not report.passed
    assert report.unclear == [("a", "what does 'soon' mean?")] * 2
    assert "what does 'soon' mean?" in report.render()


def test_runner_sees_only_rule_and_case_input() -> None:
    seen: list[tuple[str, str]] = []

    def run(rule: str, text: str) -> str:
        seen.append((rule, text))
        return "VERDICT: yes"

    run_gate("the rule", CASES[:1], run, agents=2)
    assert seen == [("the rule", "input a")] * 2


def test_verdict_comparison_ignores_case_and_spacing() -> None:
    report = run_gate("r", CASES[:1], lambda r, t: "VERDICT:  YES ", agents=2)
    assert report.passed


def test_unparseable_reply_is_a_failure() -> None:
    assert parse_reply("no idea").verdict == ""
    report = run_gate("r", CASES[:1], lambda r, t: "no idea", agents=2)
    assert not report.passed


def test_load_cases_reads_json_list_and_rejects_missing_fields(tmp_path: Path) -> None:
    path = tmp_path / "cases.json"
    path.write_text(json.dumps([{"id": "a", "input": "x", "expected": "yes"}]))
    assert load_cases(path) == [Case("a", "x", "yes")]
    path.write_text(json.dumps([{"id": "a", "input": "x"}]))
    with pytest.raises(TypeError, match="expected"):
        load_cases(path)


def _files(tmp_path: Path) -> list[str]:
    rule = tmp_path / "rule.md"
    rule.write_text("Say yes.")
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps([{"id": "a", "input": "x", "expected": "yes"}]))
    return [str(rule), str(cases)]


@pytest.mark.parametrize(("reply", "code"), [("VERDICT: yes", 0), ("VERDICT: no", 1)])
def test_command_exit_code(
    tmp_path: Path, reply: str, code: int, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["fai-prompts", "rule-gate", *_files(tmp_path), "--agents", "2"]
    with (
        patch("sys.argv", argv),
        patch(
            "llm_prompts.rule_gate.cli.model_runner",
            return_value=lambda r, t: reply,
        ),
    ):
        assert main() == code
    assert ("PASS" if code == 0 else "FAIL") in capsys.readouterr().out
