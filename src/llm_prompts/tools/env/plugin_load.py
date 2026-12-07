"""Check that the installed env loads every cline-hooks plugin."""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

from llm_prompts.common.exit_reason import ExitReason
from llm_prompts.common.python_argv import python_argv

if TYPE_CHECKING:
    from pathlib import Path

PLUGIN_LOAD_CHECK = (
    "from cline_hooks.core.plugin import get_plugin_load_failures; "
    "print(*get_plugin_load_failures(), sep=chr(10))"
)


def plugin_load_failures(python: Path) -> list[str]:
    """Return each cline-hooks plugin the env with this python fails to load."""
    result = subprocess.run(
        [*python_argv(python), "-c", PLUGIN_LOAD_CHECK],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return result.stderr.strip().splitlines()[-1:] or [f"exit {result.returncode}"]
    return [line for line in result.stdout.splitlines() if line]


def report_installed(python: Path, *, check_plugins: bool) -> None:
    """Print that the install succeeded, or list the failing plugins and exit.

    Args:
        python: The installed env's python.
        check_plugins: Whether the env holds cline-hooks to load plugins from.

    Raises:
        ExitReason: A plugin failed to load.
    """
    if check_plugins and (failures := plugin_load_failures(python)):
        raise ExitReason("plugin_load_failed", "\n".join(failures))
    sys.stdout.write("\nAll tools installed successfully.\n")
