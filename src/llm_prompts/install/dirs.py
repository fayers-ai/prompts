"""Destination directories per frontend, built from the frontend definitions."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from fai_core import Frontend


def _env_for(
    cls: type[Frontend], home: Path, env: Mapping[str, str], account: Path | None
) -> Mapping[str, str]:
    """Return ``env``, or nothing where it sets the account's default dir.

    The paths are compared after following symlinks, so an override that names the
    default through another spelling of the home directory is ignored too. Otherwise
    two installs that spell it differently record different paths, and each removes
    the other's files as stale.
    """
    override = cls.base_dir_override(home, env)
    if (
        override is not None
        and account
        and os.path.realpath(override) == os.path.realpath(account / cls.base_path)
    ):
        return {}
    return env


def build_dirs(
    home: Path,
    loaded: Mapping[str, type[Frontend]],
    env: Mapping[str, str] | None = None,
    account: Path | None = None,
) -> dict[str, dict[str, Path]]:
    """Map each frontend to the directory of each kind of file it installs.

    Args:
        home: Home directory that the frontend paths are relative to.
        loaded: Frontend classes by name.
        env: Environment that sets a frontend's base directory. Empty for a
            rooted install.
        account: The account's home directory. An override equal to a
            frontend's default there is ignored.

    Returns:
        Frontend names mapped to ``{kind: directory}``.
    """
    env = env or {}
    return {
        name: {
            kind.value: path
            for kind, path in cls.install_dirs(
                home, _env_for(cls, home, env, account)
            ).items()
        }
        for name, cls in loaded.items()
    }


def path_key(path: str | Path) -> tuple[str, str]:
    """Return ``path`` as its resolved parent directory plus its name.

    The final component is left unresolved, so a symlink to a managed file keeps
    its own identity, while another spelling of the same directory compares equal.
    """
    p = Path(path)
    return os.path.realpath(p.parent), p.name


def in_files(path: str | Path, files: Iterable[str | Path]) -> bool:
    """Return whether ``path`` is in ``files``, however its directory is spelled."""
    key = path_key(path)
    return any(path_key(f) == key for f in files)


def same_dir(a: str | Path, b: str | Path) -> bool:
    """Return whether two paths name the same directory."""
    return os.path.realpath(a) == os.path.realpath(b)
