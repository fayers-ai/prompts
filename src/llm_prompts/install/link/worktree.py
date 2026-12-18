"""Copy install sources that live in a linked git worktree instead of linking them."""

from __future__ import annotations

import filecmp
import shutil
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


def in_linked_worktree(path: Path) -> bool:
    """Tell whether ``path`` lies inside a linked git worktree.

    A linked worktree holds a ``.git`` file, not a directory, that names a
    ``worktrees`` entry of the primary checkout.

    Args:
        path: The path to check.

    Returns:
        Whether a parent of the resolved path is a linked worktree root.
    """
    for parent in (path.resolve(), *path.resolve().parents):
        marker = parent / ".git"
        if marker.is_file():
            try:
                return "/worktrees/" in marker.read_text(encoding="utf-8")
            except OSError:
                return False
        if marker.exists():
            return False
    return False


def same_tree(source: Path, dest: Path) -> bool:
    """Tell whether ``dest`` is a real copy of ``source`` with equal content.

    Args:
        source: The original file or directory.
        dest: The path that may hold a copy.

    Returns:
        Whether ``dest`` is a non-symlink with the same content as ``source``.
    """
    if dest.is_symlink() or source.is_dir() != dest.is_dir():
        return False
    if source.is_file():
        return filecmp.cmp(source, dest, shallow=False)
    comparison = filecmp.dircmp(source, dest)
    return (
        not comparison.left_only
        and not comparison.right_only
        and not comparison.funny_files
        and filecmp.cmpfiles(source, dest, comparison.common_files, shallow=False)[1:]
        == ([], [])
        and all(
            same_tree(source / name, dest / name) for name in comparison.common_dirs
        )
    )


def copy_source(source: Path, dest: Path) -> None:
    """Copy ``source`` to ``dest``, a file or a directory tree.

    Args:
        source: The file or directory to copy.
        dest: The path to create.
    """
    if source.is_dir():
        shutil.copytree(source, dest, symlinks=False)
    else:
        shutil.copy2(source, dest)
