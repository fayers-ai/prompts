"""The install, update and source commands act on a frontend by its core facts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

from fai_core.definitions.ai.frontends.antigravity import Antigravity
from fai_core.definitions.ai.frontends.kiro import Kiro
from fai_core.definitions.ai.frontends.opencode import Opencode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend

from llm_prompts.cli import _reconfigure_agents
from llm_prompts.commands.install_cmd import run_install
from llm_prompts.commands.sources import _print_sources
from llm_prompts.frontends import source_dir

if TYPE_CHECKING:
    from collections.abc import Iterator

    from conftest import FakeSubprocess
    from fai_core import Frontend


@pytest.fixture
def companion_tools(
    fake_subprocess: FakeSubprocess, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[FakeSubprocess]:
    """Route fai-hooks and fai-memory calls to fake_subprocess, with a fake home."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    with (
        patch("llm_prompts.install.user_binary", side_effect=lambda name: name),
        patch("llm_prompts.install._memory_service_exists", return_value=False),
    ):
        yield fake_subprocess


def _install_calls(fake: FakeSubprocess, tool: str) -> list[list[str]]:
    return [
        argv
        for argv in fake.commands
        if argv[:2] == [tool, "install"] and "--help" not in argv
    ]


def _run_install(
    copy: type[Frontend], *, root: Path | None = None, agent_config: str | None = None
) -> None:
    """Run the install command for `copy`, without rendering any file."""
    args = argparse.Namespace(
        agent=copy.name,
        root=root,
        no_update=True,
        verbose=False,
        agent_config=agent_config,
    )
    with patch("llm_prompts.install.main", return_value=None):
        run_install(args, MagicMock())


def test_installing_a_copy_like_antigravity_installs_its_hooks_and_memory(
    companion_tools: FakeSubprocess, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Antigravity)

    _run_install(copy)

    assert _install_calls(companion_tools, "fai-hooks") == [
        ["fai-hooks", "install", copy.name]
    ]
    assert _install_calls(companion_tools, "fai-memory") == [
        ["fai-memory", "install", copy.name]
    ]


def test_a_rooted_install_of_a_copy_runs_no_hook_or_memory_command(
    companion_tools: FakeSubprocess, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch, like=Antigravity)

    _run_install(copy, root=tmp_path / "root")

    assert [
        argv
        for argv in companion_tools.commands
        if argv[0] in ("fai-hooks", "fai-memory")
    ] == []


def test_installing_a_copy_like_kiro_installs_hooks_with_the_agent_config(
    companion_tools: FakeSubprocess, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch, like=Kiro)
    config = tmp_path / "a.json"
    config.write_text(json.dumps({"resources": []}), encoding="utf-8")

    _run_install(copy, agent_config=str(config))

    assert _install_calls(companion_tools, "fai-hooks") == [
        ["fai-hooks", "install", copy.name, str(config)]
    ]


@pytest.mark.parametrize("memory_changed", [False, True])
def test_reconfiguring_a_copy_like_opencode_wires_memory_only_when_it_changed(
    companion_tools: FakeSubprocess,
    monkeypatch: pytest.MonkeyPatch,
    memory_changed: bool,
) -> None:
    copy = new_frontend(monkeypatch, like=Opencode)

    _reconfigure_agents({copy.name: {"files": []}}, memory_changed=memory_changed)

    expected = [["fai-memory", "install", copy.name]] if memory_changed else []
    assert _install_calls(companion_tools, "fai-memory") == expected


def test_the_sources_of_a_copy_like_pi_list_its_extensions_and_seed_files(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    overlay = tmp_path / "overlay"
    own = source_dir(overlay, copy)
    files = [own / "extensions" / "e.ts", own / "seed" / "s.json"]
    for file in files:
        file.parent.mkdir(parents=True)
        file.write_text("x", encoding="utf-8")

    with (
        patch("llm_prompts.cli._get_root_dir", return_value=tmp_path / "base"),
        patch("llm_prompts.install._discover_overlay_paths", return_value=[overlay]),
    ):
        _print_sources(copy.name)

    listed = {line.strip() for line in capsys.readouterr().out.splitlines()}
    assert {str(file) for file in files} <= listed
