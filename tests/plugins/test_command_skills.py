"""Tests for skills generated from a command's ``--skill`` output."""

from __future__ import annotations

import os
import shutil
from typing import TYPE_CHECKING, Any

from cline_hooks.core.protocol import set_protocol
from cline_hooks.frontends.pi import PiProtocol
from fai_core.definitions.signal.notifiers.herdr import Herdr
import pytest

from llm_prompts.tools import plugins
from llm_prompts.tools.skills import commands as command_skills

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.real_io


@pytest.fixture
def hc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Put an `hc` stub that prints a skill without frontmatter on PATH."""
    stub = tmp_path / "bin" / "hc"
    stub.parent.mkdir()
    stub.write_text("#!/bin/sh\necho '# hc manual'\n", encoding="utf-8")
    stub.chmod(0o755)
    real_which = shutil.which

    def which(command: str, *args: Any, **kwargs: Any) -> str | None:
        return str(stub) if command == "hc" else real_which(command, *args, **kwargs)

    monkeypatch.setattr(shutil, "which", which)
    monkeypatch.setattr(command_skills, "_DETECTED", {"hc": "Use hc."})
    return stub


def _skill(name: str) -> str:
    root = command_skills.command_skills_dir() / name
    pairs = plugins.discover_skills(root, None)
    return (pairs[0][1] / "SKILL.md").read_text(encoding="utf-8")


def test_a_detected_command_gets_a_skill_with_frontmatter(hc: Path) -> None:
    for plugin in command_skills.detected_commands([]):
        command_skills.ensure_generated(plugin)

    text = _skill("hc")
    assert text.startswith('---\nname: hc\ndescription: "Use hc."\n---\n')
    assert text.endswith("# hc manual\n")


def test_a_configured_command_is_not_detected_again(hc: Path) -> None:
    assert command_skills.detected_commands([{"name": "x", "command": "hc"}]) == []


def test_refresh_reruns_the_command_only_after_it_changes(hc: Path) -> None:
    plugin = {"name": "hc", "command": "hc"}
    command_skills.ensure_generated(plugin)
    hc.write_text("#!/bin/sh\necho '# hc manual v2'\n", encoding="utf-8")
    stat = hc.stat()
    os.utime(hc, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))

    command_skills.refresh_command_skills([plugin])

    assert _skill("hc").endswith("# hc manual v2\n")


def test_a_changed_description_rewrites_the_skill(hc: Path) -> None:
    command_skills.ensure_generated({"name": "hc", "command": "hc", "description": "A"})

    command_skills.ensure_generated({"name": "hc", "command": "hc", "description": "B"})

    assert 'description: "B"' in _skill("hc")


def test_refresh_installs_a_skill_new_since_the_last_install(
    hc: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    installs: list[object] = []
    monkeypatch.setattr("llm_prompts.install.main", installs.append)
    monkeypatch.setattr("llm_prompts.render.manifest.read_manifest", lambda: {"pi": {}})

    command_skills.refresh_command_skills([])
    command_skills.refresh_command_skills([])

    assert installs == [["pi"]]


def test_a_hook_refresh_installs_nothing_where_the_config_file_is_broken(
    hc: Path, isolated_config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    installs: list[object] = []
    monkeypatch.setattr("llm_prompts.install.main", installs.append)
    set_protocol(PiProtocol())
    (isolated_config_dir / "config.toml").write_text("[work", encoding="utf-8")

    command_skills.refresh_command_skills()

    assert installs == []


def test_refresh_retries_the_install_after_it_fails(
    hc: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    installs: list[object] = []

    def failing(args: object) -> None:
        installs.append(args)
        raise SystemExit(1)

    monkeypatch.setattr("llm_prompts.install.main", failing)
    monkeypatch.setattr("llm_prompts.render.manifest.read_manifest", lambda: {"pi": {}})
    command_skills.refresh_command_skills([])
    monkeypatch.setattr("llm_prompts.install.main", installs.append)

    command_skills.refresh_command_skills([])

    assert len(installs) == 2


def test_a_skill_that_is_not_utf8_is_skipped(hc: Path) -> None:
    hc.write_text("#!/bin/sh\nprintf '\\377\\376'\n", encoding="utf-8")

    assert command_skills.ensure_generated({"name": "hc", "command": "hc"}) is None


def test_herdr_is_not_detected_where_hc_is_on_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    on_path = {"hc", Herdr.name}
    monkeypatch.setattr(command_skills, "_DETECTED", dict.fromkeys(on_path, ""))
    monkeypatch.setattr(
        shutil,
        "which",
        lambda command, *_a, **_k: command if command in on_path else None,
    )

    names = [plugin["name"] for plugin in command_skills.detected_commands([])]

    assert "hc" in names
    assert Herdr.name not in names


def test_herdr_is_detected_where_only_herdr_is_on_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(command_skills, "_DETECTED", {Herdr.name: "", "hc": ""})
    monkeypatch.setattr(
        shutil,
        "which",
        lambda command, *_a, **_k: command if command == Herdr.name else None,
    )

    names = [plugin["name"] for plugin in command_skills.detected_commands([])]

    assert names == [Herdr.name]
