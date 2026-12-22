"""Where the mcp-memory background service keeps its unit file and databases, whether update may change it, and when it is ready."""

from __future__ import annotations

import http.client
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlparse

from .. import tool_paths
from ..common.console import log
from ..home import tilde

SYSTEMD_UNIT = Path("/etc/systemd/system/mcp-memory.service")
DATABASE_NAME = "memory.db"
RESTART_TIMEOUT_SECONDS = 120
READY_TIMEOUT_SECONDS = 60
READY_POLL_SECONDS = 0.1
# Ignores proxy settings, since the memory server is usually on this machine.
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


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
        f"Skipped the memory database move, service restart and unit update, because {reason}.",
    )
    return True


def _service_unloaded() -> bool:
    """Return whether the mcp-memory unit exists but its service is not loaded (launchd) or not enabled (systemd)."""
    unit = services().memory_unit
    if not unit.exists():
        return False
    check = (
        ["launchctl", "print", f"gui/{os.getuid()}/{unit.stem}"]
        if sys.platform == "darwin"
        else ["systemctl", "is-enabled", "--quiet", unit.name]
    )
    try:
        return subprocess.run(check, capture_output=True, check=False).returncode != 0
    except OSError:
        return False


def restart_memory_service() -> None:
    """Restart the mcp-memory background service if installed and loaded."""
    from ..install import memory_binary, memory_tool

    if (binary := memory_binary()) and not _service_unloaded():
        try:
            result = subprocess.run(
                [binary, "restart"],
                check=False,
                timeout=RESTART_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            if not wait_for_memory_server():
                log(
                    "warn",
                    "Could not confirm the mcp-memory service restarted"
                    f" within {RESTART_TIMEOUT_SECONDS}s. It may still be stopping or starting.",
                )
            return
        except OSError as error:
            problem = str(error)
        else:
            if result.returncode == 0:
                wait_for_memory_server()
                return
            problem = f"exit {result.returncode}"
        log(
            "warn",
            f"Could not restart the mcp-memory service ({problem})."
            f" Run `{memory_tool()} restart` yourself.",
        )


def _answers(url: str, timeout: float) -> bool:
    """Check whether an HTTP server answers at url.

    Returns:
        Whether any HTTP response came back, whatever its status.
    """
    try:
        _DIRECT.open(url, timeout=timeout).close()
    except urllib.error.HTTPError as error:
        error.close()
    except (OSError, ValueError, OverflowError, http.client.HTTPException):
        return False
    return True


def wait_for_memory_server() -> bool:
    """Wait until pi's memory server answers HTTP, so an agent that reloads next connects to it.

    Returns:
        Whether the server answered. False where pi names no HTTP memory server.
    """
    from ..install import _pi_agent_dir, _read_mcp_servers

    server = _read_mcp_servers(_pi_agent_dir() / "mcp.json", "mcp.json").get("memory")
    url = server.get("url") if isinstance(server, dict) else None
    if not (isinstance(url, str) and urlparse(url).scheme in {"http", "https"}):
        return False
    deadline = time.monotonic() + READY_TIMEOUT_SECONDS
    while not _answers(
        url, max(min(1, deadline - time.monotonic()), READY_POLL_SECONDS)
    ):
        if time.monotonic() >= deadline:
            log(
                "warn",
                f"The mcp-memory service did not answer within {READY_TIMEOUT_SECONDS}s."
                " Reconnect its MCP server in your agent once it does.",
            )
            return False
        time.sleep(READY_POLL_SECONDS)
    return True
