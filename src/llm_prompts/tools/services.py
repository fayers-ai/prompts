"""Where the mcp-memory background service keeps its unit file and databases, and whether update may change it."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import NamedTuple

from .. import tool_paths
from ..common.console import log
from ..home import tilde

SYSTEMD_UNIT = Path("/etc/systemd/system/mcp-memory.service")
DATABASE_NAME = "memory.db"


class Services(NamedTuple):
    """The mcp-memory service files."""

    memory_unit: Path
    memory_database: Path


def services() -> Services:
    """Return the mcp-memory unit (systemd, or the macOS launch agent) and its database path."""
    unit = (
        Path.home() / "Library" / "LaunchAgents" / "com.mcp-memory.plist"
        if sys.platform == "darwin"
        else SYSTEMD_UNIT
    )
    return Services(unit, tool_paths.tool_dir("mcp-memory", "data") / DATABASE_NAME)


def serves_another_home() -> bool:
    """Return whether the installed mcp-memory service may read a database outside this HOME, warning that update leaves it.

    A systemd drop-in or EnvironmentFile can set the database path where update does not read it, so either counts.
    """
    from ..benchmark.cell.audit import live_memory

    unit = services().memory_unit
    if not unit.exists():
        return False
    live = live_memory()[0].resolve()
    if Path(f"{unit}.d").exists() or re.search(
        r"^\s*EnvironmentFile\s*=",
        unit.read_text(encoding="utf-8", errors="replace"),
        re.MULTILINE,
    ):
        reason = f"{tilde(unit)} sets its environment in another file"
    elif not live.is_relative_to(Path.home().resolve()):
        reason = f"the mcp-memory service reads {tilde(live)}, outside this HOME"
    else:
        return False
    log(
        "warn",
        f"Skipped the memory database move and service restart, because {reason}.",
    )
    return True
