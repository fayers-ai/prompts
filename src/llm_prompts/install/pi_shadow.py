"""Repoint a symlink ``pi`` launcher that shadows the managed pi."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from llm_prompts.common.console import log
from llm_prompts.home import tilde

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def nearest_pi_version(path: Path, read_version: Callable[[Path], str]) -> str:
    """Read the version of the nearest package.json above ``path``.

    Returns:
        The pi version, or "" if that package is not pi.
    """
    for parent in path.parents:
        if (parent / "package.json").is_file():
            return read_version(parent / "package.json")
    return ""


def repoint_shadowing_pi(
    launcher: Path,
    npm_dir: Path,
    managed: Path,
    read_version: Callable[[Path], str],
) -> bool:
    """Repoint a symlink ``launcher`` to the ``managed`` pi.

    Leaves a regular file, a symlink that does not resolve into a pi package, a
    launcher in a directory the user cannot write and a launcher whose repoint
    fails alone.

    Returns:
        Whether the launcher was repointed.
    """
    if not launcher.is_symlink() or not managed.exists():
        return False
    if not nearest_pi_version(launcher.resolve(), read_version):
        return False
    if not os.access(launcher.parent, os.W_OK):
        return False
    if not managed.resolve().is_relative_to(npm_dir.resolve()):
        return False
    temp = launcher.with_name(f".{launcher.name}.{os.getpid()}.llm-prompts-tmp")
    try:
        temp.unlink(missing_ok=True)
        temp.symlink_to(managed)
        temp.replace(launcher)
    except OSError:
        temp.unlink(missing_ok=True)
        return False
    log("info", f"[pi] Repointed {tilde(launcher)} to the managed pi {tilde(managed)}.")
    return True
