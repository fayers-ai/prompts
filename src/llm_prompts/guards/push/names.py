"""Find a user-listed internal name in text bound for a public host."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from llm_prompts import home

if TYPE_CHECKING:
    from pathlib import Path

PUBLIC_HOSTS = frozenset({"github.com", "gitlab.com", "bitbucket.org"})
NAMES_FILE = "internal-names.txt"
SOURCES_FILE = "internal-sources.txt"


def _names(path: Path) -> list[str]:
    """Return the names in ``path``, one per line, skipping blanks and `#` comments."""
    if not path.is_file():
        return []
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def listed_names() -> list[tuple[str, Path]]:
    """Return each listed internal name with the file that lists it.

    The files are the config dir's names and sources lists, and each overlay's
    names list.
    """
    from llm_prompts.install import _discover_overlay_paths

    config = home.config_dir()
    overlays = [path / NAMES_FILE for path in _discover_overlay_paths(quiet=True)]
    files = (config / NAMES_FILE, *overlays, config / SOURCES_FILE)
    return [(name, path) for path in files for name in _names(path)]


def name_pattern(names: list[tuple[str, Path]]) -> re.Pattern[str]:
    """Return a pattern matching any of ``names`` case-blind as a whole word."""
    groups = (
        f"(?P<n{index}>{re.escape(name)})" for index, (name, _) in enumerate(names)
    )
    return re.compile(rf"(?<!\w)(?:{'|'.join(groups)})(?!\w)", re.IGNORECASE)


def matched(names: list[tuple[str, Path]], found: re.Match[str]) -> tuple[str, Path]:
    """Return the listed name, and its file, that a ``name_pattern`` match found."""
    return names[int((found.lastgroup or "n0")[1:])]


def host(url: str) -> str:
    """Return the lowercased host of a git URL, or an empty string for a local path."""
    if "://" in url:
        return urlsplit(url).hostname or ""
    head, colon, _ = url.partition(":")
    return head.rpartition("@")[2].lower() if colon and "/" not in head else ""
