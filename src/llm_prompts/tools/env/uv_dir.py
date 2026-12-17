"""Locate the directory holding uv tool environments."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys


def _uv_tools_dir() -> Path:
    """Return the directory holding one uv tool env per installed tool."""
    return _query_uv_tools_dir() or _default_uv_tools_dir()


def _running_as_installed_tool() -> bool:
    """Return whether this process runs from the uv tool env that setup installs."""
    return Path(sys.prefix).resolve().is_relative_to(_uv_tools_dir().resolve())


def _query_uv_tools_dir() -> Path | None:
    """Return the path printed by `uv tool dir`, or None if uv cannot report it."""
    try:
        result = subprocess.run(
            ["uv", "tool", "dir"], capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return Path(result.stdout.strip()) if result.stdout.strip() else None


def _default_uv_tools_dir() -> Path:
    """Return uv's tool directory as resolved from the environment."""
    if tool_dir := os.environ.get("UV_TOOL_DIR"):
        return Path(tool_dir)
    if data_home := os.environ.get("XDG_DATA_HOME"):
        return Path(data_home) / "uv" / "tools"
    return Path.home() / ".local" / "share" / "uv" / "tools"
