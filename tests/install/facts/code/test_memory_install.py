"""Memory install and teardown run for the frontend they are given."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.kiro import Kiro
import pytest
from support.frontends import new_frontend

from llm_prompts.install import try_install_memory_for, uninstall
from llm_prompts.render.manifest import read_memory_record, write_manifest

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from conftest import FakeSubprocess

_TEARDOWN_HELP = "--agent AGENT --keep-service --kiro-agent-config PATH"


@pytest.fixture
def memory_tool(
    fake_subprocess: FakeSubprocess, real_teardown: None
) -> Iterator[FakeSubprocess]:
    """Route fai-memory and fai-hooks calls to fake_subprocess, no memory service."""
    fake_subprocess.on("fai-memory", "teardown", "--help", stdout=_TEARDOWN_HELP)
    with (
        patch("llm_prompts.install.user_binary", side_effect=lambda name: name),
        patch("llm_prompts.install._memory_service_exists", return_value=False),
    ):
        yield fake_subprocess


def _memory_calls(fake: FakeSubprocess, verb: str) -> list[str]:
    return [
        " ".join(argv)
        for argv in fake.commands
        if argv[:2] == ["fai-memory", verb] and "--help" not in argv
    ]


def test_a_copy_like_codex_installs_memory_and_then_sets_up_the_service(
    memory_tool: FakeSubprocess, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Codex)

    try_install_memory_for(copy)

    assert memory_tool.commands == [
        ["fai-memory", "install", copy.name],
        ["fai-memory", "setup-service"],
    ]


def test_a_copy_like_kiro_installs_memory_with_the_agent_config(
    memory_tool: FakeSubprocess, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch, like=Kiro)
    config = str(tmp_path / "a.json")

    try_install_memory_for(copy, config)

    assert memory_tool.commands[0] == ["fai-memory", "install", copy.name, config]


def test_a_memory_install_records_the_copy(
    memory_tool: FakeSubprocess, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Codex)

    try_install_memory_for(copy)

    assert read_memory_record()["agents"] == [copy.name]


def test_without_the_memory_tool_nothing_runs_or_is_recorded(
    fake_subprocess: FakeSubprocess, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Codex)
    before = read_memory_record()

    with patch("llm_prompts.install.user_binary", return_value=None):
        try_install_memory_for(copy)

    assert (fake_subprocess.commands, read_memory_record()) == ([], before)


def test_uninstalling_the_only_memory_copy_tears_down_the_service(
    memory_tool: FakeSubprocess, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=ClaudeCode)
    write_manifest(copy.name, [])
    try_install_memory_for(copy)

    uninstall([copy.name])

    assert _memory_calls(memory_tool, "teardown") == [
        f"fai-memory teardown --agent {copy.name}"
    ]


def test_uninstalling_one_of_two_memory_copies_keeps_the_service_and_the_other(
    memory_tool: FakeSubprocess, monkeypatch: pytest.MonkeyPatch
) -> None:
    removed = new_frontend(monkeypatch, like=ClaudeCode)
    kept = new_frontend(monkeypatch, like=Codex)
    for copy in (removed, kept):
        write_manifest(copy.name, [])
        try_install_memory_for(copy)

    uninstall([removed.name])

    assert _memory_calls(memory_tool, "teardown") == [
        f"fai-memory teardown --agent {removed.name} --keep-service"
    ]
    assert read_memory_record()["agents"] == [kept.name]


def test_uninstalling_a_copy_like_kiro_tears_down_its_agent_config(
    memory_tool: FakeSubprocess, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch, like=Kiro)
    config = str(tmp_path / "a.json")
    write_manifest(copy.name, [], agent_config=config)
    try_install_memory_for(copy, config)

    uninstall([copy.name])

    assert _memory_calls(memory_tool, "teardown") == [
        f"fai-memory teardown --agent {copy.name} --kiro-agent-config {config}"
    ]


def test_uninstalling_a_copy_like_kiro_runs_the_hook_uninstall_with_its_config(
    memory_tool: FakeSubprocess, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch, like=Kiro)
    config = str(tmp_path / "a.json")
    write_manifest(copy.name, [], agent_config=config)

    uninstall([copy.name])

    assert ["fai-hooks", "uninstall", copy.name, config] in memory_tool.commands
