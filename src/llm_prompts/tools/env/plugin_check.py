"""Check that every cline-hooks plugin of the installed env loads."""

from __future__ import annotations

import os
import subprocess
from typing import TYPE_CHECKING

from llm_prompts.common.python_argv import python_argv

if TYPE_CHECKING:
    from pathlib import Path

_CHECK = (
    "from cline_hooks.core.plugin import get_plugin_load_failures\n"
    "print(*get_plugin_load_failures(), sep='\\n')"
)


def env_python(env_dir: Path) -> Path:
    """Return the interpreter of a uv tool env, which sits under Scripts on Windows."""
    return (
        env_dir
        / ("Scripts" if os.name == "nt" else "bin")
        / ("python.exe" if os.name == "nt" else "python")
    )


def load_failures(python: Path) -> list[str]:
    """Return one line per cline-hooks plugin that fails to load in the env."""
    try:
        result = subprocess.run(
            [*python_argv(python), "-c", _CHECK],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as error:
        return [f"plugin check could not run: {error}"]
    if result.returncode != 0:
        detail = result.stderr.strip().splitlines()
        return [
            "plugin check failed: "
            + (detail[-1] if detail else f"exit {result.returncode}")
        ]
    return result.stdout.splitlines()


def install_summary(python: Path, *, applies: bool) -> str:
    """Return the line that ends an install: success, or the plugins that failed.

    Args:
        python: The installed env's interpreter.
        applies: Whether the env holds cline-hooks.
    """
    failures = load_failures(python) if applies else []
    if not failures:
        return "\nAll tools installed successfully."
    return "\nInstalled, but these plugins failed to load:\n" + "\n".join(
        f"  {failure}" for failure in failures
    )
