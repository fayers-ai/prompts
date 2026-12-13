"""Destination directories per frontend, built from the frontend definitions."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from fai_core import Frontend


def _env_for(
    cls: type[Frontend], home: Path, env: Mapping[str, str], account: Path | None
) -> Mapping[str, str]:
    """Return ``env``, or nothing where it sets the account's default dir."""
    override = cls.base_dir_override(home, env)
    if override is not None and account and override == account / cls.base_path:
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
