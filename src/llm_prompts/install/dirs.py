"""Destination directories per frontend, built from the frontend definitions."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from fai_core import Frontend


def build_dirs(
    home: Path,
    loaded: Mapping[str, type[Frontend]],
    roots: Mapping[str, Path] | None = None,
) -> dict[str, dict[str, Path]]:
    """Map each frontend to the directory of each kind of file it installs.

    Args:
        home: Home directory that the frontend paths are relative to.
        loaded: Frontend classes by name.
        roots: Per-frontend replacement for the directory of its rules. Every
            other kind moves with it where it lies below the rules directory.

    Returns:
        Frontend names mapped to ``{kind: directory}``.
    """
    roots = roots or {}
    result: dict[str, dict[str, Path]] = {}
    for name, cls in loaded.items():
        paths = {kind.value: home / rel for kind, rel in cls.install_paths.items()}
        root = roots.get(name)
        if root is not None and "rules" in paths:
            base = paths["rules"]
            paths = {
                kind: root / path.relative_to(base)
                if path.is_relative_to(base)
                else path
                for kind, path in paths.items()
            }
        result[name] = paths
    return result
