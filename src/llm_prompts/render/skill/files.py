"""Tell the files fai-prompts wrote into a skill directory from the user's own."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from llm_prompts.common.console import log
from llm_prompts.render.skill.v1_files import V1_SKILL_FILES

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator

MARKER = ".llm-prompts"
SKILL_FILE = "SKILL.md"
OWN_FILES = (SKILL_FILE, MARKER)


def _entries(folder: Path) -> Iterator[Path]:
    """Yield each file and link under ``folder``, relative to it."""
    for root, folders, names in os.walk(folder):
        for name in (*names, *folders):
            path = Path(root, name)
            if path.is_symlink() or not path.is_dir():
                yield path.relative_to(folder)


def _generated(relative: Path) -> bool:
    return "__pycache__" in relative.parts or relative.suffix == ".pyc"


def _links_to_source(folder: Path, relative: Path) -> bool:
    """Return whether an entry links to its path in a skill source, or a deleted one."""
    link = folder / relative
    ending = f"/{folder.name}/{relative.as_posix()}"
    if not link.is_symlink() or not (target := str(link.readlink())).endswith(ending):
        return False
    source = Path(target.removesuffix(f"/{relative.as_posix()}"))
    return not source.is_dir() or (source / SKILL_FILE).is_file()


def marker_lines(folder: Path) -> list[str]:
    """Return the marker's lines: the directory name, then each installed file.

    A marker v1 wrote holds only the name.
    """
    marker = folder / MARKER
    return marker.read_text(encoding="utf-8").splitlines() if marker.is_file() else []


def write_marker(folder: Path, installed: Iterable[str]) -> None:
    """Record in ``folder`` its name and the files installed in it."""
    text = "\n".join((folder.name, *sorted(installed)))
    marker = folder / MARKER
    if not marker.is_file() or marker.read_text(encoding="utf-8") != text:
        marker.write_text(text, encoding="utf-8")


def is_installed(folder: Path) -> bool:
    """Return whether an install owns ``folder``: one with no own file is the user's."""
    return any(os.path.lexists(folder / name) for name in OWN_FILES)


def installed_files(folder: Path, layers: Iterable[Path] = ()) -> set[str]:
    """Return the files in ``folder`` that an install wrote, relative to it.

    Args:
        folder: Installed skill directory.
        layers: The skill's current source directories, which name the files of
            an install that recorded none.
    """
    if not is_installed(folder):
        return set()
    recorded = marker_lines(folder)[1:]
    known = {
        *OWN_FILES,
        *(
            recorded
            or (
                *V1_SKILL_FILES.get(folder.name, ()),
                *(path.as_posix() for layer in layers for path in _entries(layer)),
            )
        ),
    }
    return {
        path.as_posix()
        for path in _entries(folder)
        if path.as_posix() in known
        or _generated(path)
        or (not recorded and _links_to_source(folder, path))
    }


def user_files(folder: Path) -> list[str]:
    """Return the files in ``folder`` that no install wrote, none where it is a link."""
    if folder.is_symlink():
        return []
    entries = {path.as_posix() for path in _entries(folder)}
    return sorted(entries - installed_files(folder))


def delete(folder: Path, names: set[str]) -> None:
    """Delete the named files of ``folder``, then it and its folders where empty.

    ``OWN_FILES`` go last, so the next run finishes a stopped one.
    """
    own = [name for name in OWN_FILES if name in names]
    for path in (folder / name for name in (*names.difference(own), *own)):
        if path.is_symlink() or path.is_file():
            path.unlink()
    for root, _, _ in os.walk(folder, topdown=False):
        if not any(Path(root).iterdir()):
            Path(root).rmdir()


def remove(
    folder: Path,
    record_change: Callable[[str, str, str], None],
    layers: Iterable[Path] = (),
) -> None:
    """Remove a skill directory no longer installed, but keep the user's files in it.

    Args:
        folder: Installed skill directory.
        record_change: Records a removal for the end-of-run summary.
        layers: The skill's current source directories.
    """
    installed = installed_files(folder, layers)
    delete(folder, installed)
    if folder.is_dir() and not installed:
        return
    log("debug", f"Removed stale directory: {folder.name}")
    record_change("Removed", "stale files", folder.name)
    if folder.is_dir():
        kept = ", ".join(user_files(folder))
        log("info", f"Kept your files in the removed skill {folder}: {kept}")
