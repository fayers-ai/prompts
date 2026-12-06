"""Save a copy of a uv tool env before it updates, and put it back."""

from __future__ import annotations

import contextlib
from pathlib import Path
import shlex
import shutil
import tomllib

from llm_prompts.common.python_argv import python_argv

STARTUP_CHECK = "import llm_prompts.cli, cline_hooks.core.user_install"


_RECOVER_SCRIPT = """#!/bin/sh
env={env}
copy={copy}
if [ ! -d "$copy" ]; then
    echo "No saved env at $copy" >&2
    exit 1
fi
if [ -e "$env" ]; then
    rm -r "$env" </dev/null || exit 1
fi
mv "$copy" "$env" || exit 1
{python} -c {check} || {{
    echo "Restored $env, but it cannot start" >&2
    exit 1
}}
echo "Restored $env"
"""


def entrypoint_paths(env_dir: Path) -> list[Path]:
    """Return where the env's receipt says its scripts are installed."""
    try:
        entrypoints = (
            tomllib.loads((env_dir / "uv-receipt.toml").read_text(encoding="utf-8"))
            .get("tool", {})
            .get("entrypoints", [])
        )
        return [Path(e["install-path"]) for e in entrypoints if "install-path" in e]
    except (OSError, ValueError, KeyError):
        return []


def recover_script(env_dir: Path) -> Path | None:
    """Return where llm-prompts-recover goes, next to the env's scripts."""
    paths = entrypoint_paths(env_dir)
    return paths[0].with_name("llm-prompts-recover") if paths else None


def write_recover_script(env_dir: Path, snapshot: Path) -> None:
    """Write llm-prompts-recover next to the env's scripts.

    The script restores the env's last-good copy.
    """
    if (script := recover_script(env_dir)) is None:
        return
    script.write_text(
        _RECOVER_SCRIPT.format(
            env=shlex.quote(str(env_dir)),
            copy=shlex.quote(str(snapshot)),
            python=shlex.join(python_argv(env_dir / "bin" / "python")),
            check=shlex.quote(STARTUP_CHECK),
        ),
        encoding="utf-8",
    )
    script.chmod(0o755)


def trash_path(path: Path) -> Path:
    """Return where a directory moves before it is deleted."""
    return path.with_name(f"{path.name}.trash")


def discard(path: Path) -> None:
    """Delete a directory, first renaming it to its trash path.

    A cut-short delete then leaves no copy under its name.
    """
    trash = trash_path(path)
    shutil.rmtree(trash, ignore_errors=True)
    with contextlib.suppress(OSError):
        path.rename(trash)
    shutil.rmtree(trash, ignore_errors=True)


def relink_entrypoints(env_dir: Path) -> None:
    """Link each receipt script that is missing back to the env's own copy of it."""
    for path in entrypoint_paths(env_dir):
        script = env_dir / "bin" / path.name
        if script.exists() and not path.exists():
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)
                path.symlink_to(script)
