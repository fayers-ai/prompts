"""Tests for the cline-hooks plugin load check that ends an install."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from llm_prompts.tools.env import plugin_check

if TYPE_CHECKING:
    from conftest import FakeSubprocess
    import pytest


def test_the_install_summary_reports_a_check_that_cannot_run(
    fake_subprocess: FakeSubprocess,
) -> None:
    fake_subprocess.on_match(
        lambda argv: "get_plugin_load_failures" in argv[-1],
        returncode=1,
        stderr="ModuleNotFoundError: No module named 'cline_hooks'\n",
    )

    summary = plugin_check.install_summary(Path("python"), applies=True)

    assert "All tools installed successfully." not in summary
    assert "No module named 'cline_hooks'" in summary


def test_load_failures_reads_the_env_interpreters_output(
    fake_subprocess: FakeSubprocess,
) -> None:
    fake_subprocess.on_match(
        lambda argv: "get_plugin_load_failures" in argv[-1],
        stdout="bash-shape failed\nother failed\n",
    )

    assert plugin_check.load_failures(Path("python")) == [
        "bash-shape failed",
        "other failed",
    ]


def test_the_env_interpreter_follows_the_platform_layout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_dir = Path("env")
    monkeypatch.setattr(os, "name", "nt")
    python = plugin_check.env_python(env_dir)
    assert python.as_posix().endswith("env/Scripts/python.exe")
