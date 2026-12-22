"""Tests that benchmark agent ids and template names come from fai-core."""

from __future__ import annotations

import ast
import json
from pathlib import Path
import subprocess
from typing import TYPE_CHECKING

import fai_core
from fai_core import CliFacts
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
from fai_core.definitions.ai.model_providers.amazon_bedrock import AmazonBedrock

from llm_prompts import frontends
from llm_prompts.benchmark.agents import AGENTS
from llm_prompts.benchmark.agents.claude import ClaudeAdapter
from llm_prompts.benchmark.agents.pi import PiAdapter
from llm_prompts.benchmark.types import (
    DEFAULT_GATE,
    Cell,
    MemoryHandle,
    PreparedCell,
    Scenario,
    Variant,
)

if TYPE_CHECKING:
    import pytest

ROOT = Path(__file__).resolve().parents[3]
AGENT_SOURCES = (
    "src/llm_prompts/benchmark/agents/__init__.py",
    "src/llm_prompts/benchmark/agents/claude.py",
    "src/llm_prompts/benchmark/agents/pi.py",
    "src/llm_prompts/benchmark/types.py",
)


def test_agent_ids_are_the_core_cli_binary_names() -> None:
    assert set(AGENTS) == {ClaudeCode.cli().binary, Pi.cli().binary}


def test_template_names_are_the_core_frontend_names() -> None:
    assert ClaudeAdapter.template_name == ClaudeCode.name
    assert PiAdapter.template_name == Pi.name


def test_every_pi_command_starts_with_the_core_pi_binary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binary = "pi-renamed"
    monkeypatch.setattr(Pi, "cli", classmethod(lambda cls: CliFacts(binary=binary)))
    monkeypatch.delenv("AWS_REGION", raising=False)
    listed: list[list[str]] = []

    def fake_run(argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        listed.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="")

    monkeypatch.setattr("llm_prompts.benchmark.agents.pi.subprocess.run", fake_run)
    scenario = Scenario(
        "s", "light", (Pi.name,), Path("ws"), "demo", "go", 1, DEFAULT_GATE, (), ()
    )
    variant = Variant("a", "main", "k", Path("src"), Path("venv"), {})
    prepared = PreparedCell(
        Cell(variant, Pi.name, scenario, 0), tmp_path, tmp_path / "home",
        tmp_path / "ws", {}, MemoryHandle("http://127.0.0.1:1", 1, tmp_path / "db"), (),
    )  # fmt: skip
    adapter = PiAdapter()

    adapter.judge_env("m", 1)

    assert adapter.command(prepared, scenario, "m")[0] == binary
    assert adapter.judge_argv("x")[0] == binary
    assert [argv[0] for argv in listed] == [binary]


def test_pi_sets_up_a_provider_only_when_the_overlay_pi_source_folder_chooses_one(
    tmp_path: Path,
) -> None:
    adapter = PiAdapter()
    assert adapter.sets_up_provider(tmp_path) is False

    settings = frontends.source_dir(tmp_path, Pi) / "settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({"defaultProvider": AmazonBedrock.name}))

    assert adapter.sets_up_provider(tmp_path) is True


def test_agent_sources_hold_no_frontend_name_literal_and_no_allowlist_entry() -> None:
    names = {d.name for d in fai_core.discover()} | set(frontends.names())
    for source in AGENT_SOURCES:
        tree = ast.parse((ROOT / source).read_text())
        docstrings = {
            id(node.body[0].value)
            for node in ast.walk(tree)
            if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef)
            and node.body
            and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
        }
        literals = [
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstrings
            and node.value in names
        ]
        assert literals == [], source

    allowlist = json.loads((ROOT / ".github" / "name-check-allowlist.json").read_text())
    assert not set(AGENT_SOURCES) & set(allowlist)
