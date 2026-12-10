"""Overlay watcher context sources merged into the pi and Claude Code installs."""

from __future__ import annotations

from pathlib import Path
import shutil
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence


def watcher_source_files(source_dirs: Iterable[Path]) -> dict[Path, bytes]:
    """Merge the ``watcher-sources`` directories beside the agent directories.

    Args:
        source_dirs: Agent directories (``<prompts root>/<agent>/<kind>``), core first.

    Returns:
        ``watcher-sources/<name>.js`` to bytes, a later root winning on a name,
        and the ``index.js`` that imports each in its own try/catch, which
        the frontends load at start.
    """
    merged: dict[str, bytes] = {}
    for source_dir in source_dirs:
        folder = source_dir.parent.parent / "watcher-sources"
        merged.update(
            {
                path.name: path.read_bytes()
                for path in sorted(folder.glob("*.js"))
                if path.name != "index.js"
            }
        )
    index = "".join(
        f"try {{ await import({'./' + name!r}); }} "
        f'catch (error) {{ console.error("watcher source {name} skipped:", error); }}\n'
        for name in sorted(merged)
    )
    return {
        **{Path("watcher-sources") / name: data for name, data in merged.items()},
        Path("watcher-sources/index.js"): index.encode(),
    }


def copy_core(source: Path, dest: Path, source_dirs: Sequence[Path]) -> None:
    """Copy a directory, adding the watcher sources of ``source_dirs`` unless empty."""
    shutil.copytree(source, dest)
    merged = watcher_source_files(source_dirs) if source_dirs else {}
    for rel, data in merged.items():
        (dest / rel).parent.mkdir(exist_ok=True)
        (dest / rel).write_bytes(data)
