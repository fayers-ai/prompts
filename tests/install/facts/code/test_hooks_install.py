"""Hook install runs the core hook install method of the frontend it is given."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import patch

from fai_core import HookInstall
from fai_core.definitions.ai.frontends.antigravity import Antigravity
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.kiro import Kiro
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend

from llm_prompts.install import (
    AGENT_CLASSES,
    main as install_main,
    patch_kiro_agent_config,
    try_install_hooks_for,
    uninstall,
)
from llm_prompts.render.manifest import write_manifest

if TYPE_CHECKING:
    from collections.abc import Iterator

    from conftest import FakeSubprocess
    from fai_core import Frontend


@pytest.fixture
def hooks_tool(
    fake_subprocess: FakeSubprocess,
    real_teardown: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Iterator[FakeSubprocess]:
    """Route fai-hooks calls to fake_subprocess, with a fake home."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    for frontend in (Pi, ClaudeCode, Kiro, Antigravity):
        if frontend.base_dir_env:
            monkeypatch.delenv(frontend.base_dir_env, raising=False)
    with patch("llm_prompts.install.user_binary", side_effect=lambda name: name):
        yield fake_subprocess


def _hook_calls(fake: FakeSubprocess, verb: str) -> list[str]:
    return [
        " ".join(argv)
        for argv in fake.commands
        if argv[:2] == ["fai-hooks", verb] and "--help" not in argv
    ]


def test_a_copy_like_claude_code_installs_by_its_own_name(
    hooks_tool: FakeSubprocess, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=ClaudeCode)

    try_install_hooks_for(copy)

    assert _hook_calls(hooks_tool, "install") == [f"fai-hooks install {copy.name}"]


def test_a_copy_like_kiro_installs_with_the_agent_config(
    hooks_tool: FakeSubprocess, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch, like=Kiro)
    config = str(tmp_path / "a.json")

    try_install_hooks_for(copy, config)

    assert _hook_calls(hooks_tool, "install") == [
        f"fai-hooks install {copy.name} {config}"
    ]


def test_a_copy_like_pi_runs_with_its_base_dir_env_set(
    hooks_tool: FakeSubprocess, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    assert copy.base_dir_env

    try_install_hooks_for(copy)

    (call,) = [
        kwargs
        for argv, kwargs in hooks_tool.calls
        if argv[:2] == ["fai-hooks", "install"]
    ]
    assert call["env"][copy.base_dir_env] == str(tmp_path / "home" / copy.base_path)


@pytest.mark.usefixtures("bare_tree")
def test_installing_a_frontend_that_hooks_in_install_installs_its_hooks(
    hooks_tool: FakeSubprocess, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Antigravity)
    monkeypatch.setattr(copy, "hook_install", HookInstall.IN_INSTALL)
    monkeypatch.setitem(AGENT_CLASSES, copy.name, AGENT_CLASSES[Antigravity.name])

    install_main([copy.name])

    assert _hook_calls(hooks_tool, "install") == [f"fai-hooks install {copy.name}"]


@pytest.mark.usefixtures("bare_tree")
def test_a_failed_hook_install_of_another_frontend_is_no_pi_failure(
    hooks_tool: FakeSubprocess, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Antigravity)
    monkeypatch.setattr(copy, "hook_install", HookInstall.IN_INSTALL)
    monkeypatch.setitem(AGENT_CLASSES, copy.name, AGENT_CLASSES[Antigravity.name])
    hooks_tool.on("fai-hooks", "install", returncode=1)

    assert not install_main([copy.name])


def test_a_copy_without_a_hook_install_method_runs_no_command(
    hooks_tool: FakeSubprocess, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi, hook_install=None)

    failed = try_install_hooks_for(copy)

    assert (failed, hooks_tool.commands) == (False, [])


def test_a_failing_hook_command_makes_the_install_report_failure(
    hooks_tool: FakeSubprocess, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    hooks_tool.on("fai-hooks", "install", returncode=1)

    assert try_install_hooks_for(copy) is True


def test_uninstalling_a_copy_like_antigravity_runs_the_hook_uninstall(
    hooks_tool: FakeSubprocess, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Antigravity)
    write_manifest(copy.name, [])

    uninstall([copy.name])

    assert _hook_calls(hooks_tool, "uninstall") == [f"fai-hooks uninstall {copy.name}"]


def test_uninstalling_a_copy_without_a_hook_install_method_runs_no_hook_uninstall(
    hooks_tool: FakeSubprocess, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Antigravity, hook_install=None)
    write_manifest(copy.name, [])

    uninstall([copy.name])

    assert _hook_calls(hooks_tool, "uninstall") == []


def test_patching_a_copy_like_kiro_adds_resources_under_its_own_folders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy: type[Frontend] = new_frontend(monkeypatch, like=Kiro)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    config = tmp_path / "agent.json"
    config.write_text(json.dumps({"resources": []}), encoding="utf-8")

    patch_kiro_agent_config(str(config), copy)

    rules, skills = json.loads(config.read_text(encoding="utf-8"))["resources"]
    own = str(tmp_path / "home" / copy.base_path)
    assert rules.startswith(f"file://{own}")
    assert skills.startswith(f"skill://{own}")
