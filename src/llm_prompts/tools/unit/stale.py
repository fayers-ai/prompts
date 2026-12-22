"""Check whether the installed memory unit differs from the rendered one."""

from __future__ import annotations

import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import tempfile

from llm_prompts.common.console import log
from llm_prompts.tools.services import serves_another_home, services

_SETUP_TIMEOUT_SECONDS = 60
# Stands in for sudo: `tee` saves its input to the capture file.
# Any other command does nothing.
_FAKE_SUDO = """#!/bin/sh
if [ "$1" = "tee" ]; then cat > "$CAPTURE_FILE"; fi
exit 0
"""


def rendered_unit(binary: str, db_path: str | None = None) -> str | None:
    """Return the unit text `setup-service` would write, changing nothing.

    A stand-in sudo on PATH captures the unit. Only systemd units are checked.
    `setup-service` still writes the memory config file and creates the
    parent folder of its log path, as the real run does. The dry run also
    adopts env settings from the caller's shell into that config file.

    Args:
        binary: The memory executable.
        db_path: The database path to render with, else the default.

    Returns:
        The unit text, or None where it could not be rendered.
    """
    if platform.system() != "Linux":
        return None
    with tempfile.TemporaryDirectory() as temp:
        fake = Path(temp) / "sudo"
        fake.write_text(_FAKE_SUDO, encoding="utf-8")
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
        capture = Path(temp) / "unit"
        env = {
            **os.environ,
            "PATH": f"{temp}{os.pathsep}{os.environ.get('PATH', '')}",
            "CAPTURE_FILE": str(capture),
        }
        try:
            subprocess.run(
                [binary, "setup-service", *_db_args(db_path)],
                env=env,
                check=False,
                capture_output=True,
                timeout=_SETUP_TIMEOUT_SECONDS,
            )
            if not capture.exists():
                return None
            # The unit records PATH, so drop the stand-in sudo folder from it.
            return capture.read_text(encoding="utf-8").replace(
                f"{temp}{os.pathsep}", ""
            )
        except (OSError, subprocess.TimeoutExpired):
            return None


_DB_ENV = re.compile(r"^\s*Environment=\"?MCP_MEMORY_DB_PATH=([^\"\n]+)", re.MULTILINE)


def _db_args(db_path: str | None) -> list[str]:
    """Return the `--db-path` arguments for `setup-service`, none without a path."""
    return ["--db-path", db_path] if db_path else []


def installed_db_path(unit: str) -> str | None:
    """Return the database path the installed unit sets, or None."""
    match = _DB_ENV.search(unit)
    return match.group(1).strip() if match else None


# `Environment=` variables that follow the caller's shell, not the install.
_SHELL_ENV = re.compile(
    r"^\s*Environment=\"?(PATH|DO_NOT_TRACK|[A-Z_]*TELEMETRY[A-Z_]*|CI)=",
)


def _without_shell_env(unit: str) -> str:
    """Return the unit text without `Environment=` lines set by the caller's shell."""
    return "\n".join(line for line in unit.splitlines() if not _SHELL_ENV.match(line))


_checked = False
_rerendered = False


def reset_checked() -> None:
    """Allow the next stale check to run again and clear the re-render mark."""
    global _checked, _rerendered  # ruff: ignore[global-statement]
    _checked = False
    _rerendered = False


def mark_rerendered() -> None:
    """Record that this process re-rendered the unit, so the service needs a restart."""
    global _rerendered  # ruff: ignore[global-statement]
    _rerendered = True


def unit_rerendered() -> bool:
    """Return whether this process re-rendered the unit."""
    return _rerendered


def unit_needs_update(binary: str) -> bool:
    """Return whether the unit is stale, checking once per process.

    One install or update runs the memory step for each agent. Later calls
    return False so the service is not set up and warned about again.
    """
    global _checked  # ruff: ignore[global-statement]
    if _checked:
        return False
    _checked = True
    return unit_is_stale(binary)


def unit_is_stale(binary: str) -> bool:
    """Return whether the installed unit differs from the rendered one."""
    unit = services().memory_unit
    if not unit.exists():
        return False
    try:
        installed = unit.read_text(encoding="utf-8")
    except OSError:
        return False
    rendered = rendered_unit(binary, installed_db_path(installed))
    return rendered is not None and _without_shell_env(rendered) != _without_shell_env(
        installed
    )


def refresh_memory_unit(binary: str) -> None:
    """Re-render the mcp-memory service unit where it is stale.

    Does nothing for a service that serves another home. Marks the unit as
    re-rendered so the caller restarts the service.

    Args:
        binary: The memory executable.
    """
    global _checked  # ruff: ignore[global-statement]
    from llm_prompts.install import _memory_service_exists, _run_tool

    if _checked:
        return
    if serves_another_home():
        _checked = True
        return
    if not _memory_service_exists():
        return
    if not unit_needs_update(binary):
        return
    try:
        db_path = installed_db_path(services().memory_unit.read_text(encoding="utf-8"))
    except OSError:
        db_path = None
    if _run_tool([binary, "setup-service", *_db_args(db_path)]):
        log(
            "warn",
            "The mcp-memory service unit differs from the current one"
            " and was not updated. Run `fai-memory setup-service`"
            " with sudo access to update it.",
        )
    else:
        mark_rerendered()
