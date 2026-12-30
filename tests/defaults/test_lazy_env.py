"""Environment a hook child inherits is read per call, not when a module is imported."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

from llm_prompts.guards.push import leak_names

if TYPE_CHECKING:
    from pathlib import Path


def _fake(directory: Path, name: str) -> Path:
    """Put an executable ``name`` alone on a new PATH dir."""
    tool = directory / name
    tool.write_text("#!/bin/sh\n")
    tool.chmod(0o755)
    return tool


@pytest.fixture
def only_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", str(bin_dir))
    return bin_dir


def _first_arg(run: MagicMock) -> str:
    return str(run.call_args.args[0][0])


def test_leak_names_git_follows_path(only_path: Path, tmp_path: Path) -> None:
    tool = _fake(only_path, "git")
    with patch("subprocess.run") as run:
        run.return_value.returncode = 1
        leak_names._lines(tmp_path, "log")
    assert _first_arg(run) == str(tool)
