"""Tests that the benchmark command reads agent ids from core CLI binaries."""

from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import shutil
from typing import TYPE_CHECKING

import fai_core
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi

from llm_prompts import frontends
from llm_prompts.benchmark.agents import AGENTS
from llm_prompts.benchmark.cli.arguments import add_arguments
from llm_prompts.benchmark.command import RunOptions
from llm_prompts.benchmark.report.compare import usage
from llm_prompts.benchmark.scenarios.checks.judge import judge_harness
from llm_prompts.benchmark.types import ResultRow

if TYPE_CHECKING:
    import pytest

ROOT = Path(__file__).resolve().parents[3]
BENCHMARK = "src/llm_prompts/benchmark"
CLI_SOURCES = (
    f"{BENCHMARK}/command.py",
    f"{BENCHMARK}/cli/arguments.py",
    f"{BENCHMARK}/scenarios/checks/judge.py",
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    add_arguments(parser)
    return parser


def _string_literals(source: str) -> set[str]:
    tree = ast.parse((ROOT / source).read_text())
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef)
            and ast.get_docstring(node, clean=False) is not None
        ):
            node.body = node.body[1:]
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }


def test_the_judge_choices_are_auto_and_every_agent_id() -> None:
    (judge,) = (a for a in _parser()._actions if a.dest == "judge")

    assert list(judge.choices or ()) == ["auto", *AGENTS]


def test_the_auto_judge_is_pi_when_its_binary_is_on_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    binary = Pi.cli().binary
    monkeypatch.setattr(
        shutil, "which", lambda name, *a, **k: "/bin/x" if name == binary else None
    )

    assert judge_harness("auto") == Pi.cli().binary


def test_the_auto_judge_is_claude_code_when_the_pi_binary_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: None)

    assert judge_harness("auto") == ClaudeCode.cli().binary


def test_a_feature_without_agents_runs_on_pi_alone() -> None:
    args = _parser().parse_args(["--feature", "context-fold"])

    assert RunOptions.from_args(args).agents == (Pi.cli().binary,)


def test_the_usage_counts_the_rows_run_with_claude_code() -> None:
    rows = [
        ResultRow(variant="a", agent=ClaudeCode.cli().binary, scenario="s"),
        ResultRow(variant="b", agent=ClaudeCode.cli().binary, scenario="s"),
        ResultRow(variant="a", agent=Pi.cli().binary, scenario="s"),
    ]

    assert usage(rows).claude_runs == 2


def test_the_cli_sources_hold_no_frontend_name_and_no_allowlist_entry() -> None:
    names = {d.name for d in fai_core.discover()} | set(frontends.names())
    for source in CLI_SOURCES:
        assert _string_literals(source) & names == set(), source

    allowlist = json.loads((ROOT / ".github" / "name-check-allowlist.json").read_text())
    assert not set(CLI_SOURCES) & set(allowlist)


def test_the_report_comparison_holds_no_agent_id_literal() -> None:
    assert _string_literals(f"{BENCHMARK}/report/compare.py") & set(AGENTS) == set()
