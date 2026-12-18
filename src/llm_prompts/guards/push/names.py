"""Find a user-listed name in text bound for a public host."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from llm_prompts import code_hosts, home

if TYPE_CHECKING:
    from pathlib import Path

NAMES_FILE = "internal-names.txt"
SOURCES_FILE = "internal-sources.txt"
MIN_SOURCE_NAME_LENGTH = 4


class NamesFileError(Exception):
    """A name list exists but cannot be read."""


def _names(path: Path) -> list[str]:
    """Return the names in ``path``, one per line, skipping blanks and `#` comments.

    Raises:
        NamesFileError: ``path`` exists but cannot be read.
    """
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        msg = (
            f"MUST NOT continue: the name list {path} cannot be read ({error})."
            " Fix or remove that file, then run the command again."
        )
        raise NamesFileError(msg) from error
    lines = (line.strip() for line in text.splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def listed_names() -> list[tuple[str, Path]]:
    """Return each listed name with the file that lists it.

    The files are the config dir's names and sources lists, and each overlay's
    names list. A sources name shorter than ``MIN_SOURCE_NAME_LENGTH`` is
    skipped, as it matches ordinary words.
    """
    from llm_prompts.install import _discover_overlay_paths

    config = home.config_dir()
    overlays = [path / NAMES_FILE for path in _discover_overlay_paths(quiet=True)]
    files = (config / NAMES_FILE, *overlays, config / SOURCES_FILE)
    return [
        (name, path)
        for path in files
        for name in _names(path)
        if path.name != SOURCES_FILE or len(name) >= MIN_SOURCE_NAME_LENGTH
    ]


def name_pattern(
    names: list[tuple[str, Path]], *, left_boundary: bool = True
) -> re.Pattern[str]:
    """Return a pattern matching any of ``names`` case-blind as a whole word.

    Without ``left_boundary`` a name may follow a word character.
    """
    groups = (
        f"(?P<n{index}>{re.escape(name)})" for index, (name, _) in enumerate(names)
    )
    left = r"(?<!\w)" if left_boundary else ""
    return re.compile(rf"{left}(?:{'|'.join(groups)})(?!\w)", re.IGNORECASE)


def matched(names: list[tuple[str, Path]], found: re.Match[str]) -> tuple[str, Path]:
    """Return the listed name, and its file, that a ``name_pattern`` match found."""
    return names[int((found.lastgroup or "n0")[1:])]


def host(url: str) -> str:
    """Return the lowercased host of a git URL, or an empty string for a local path."""
    if "://" in url:
        return urlsplit(url).hostname or ""
    head, colon, _ = url.partition(":")
    return head.rpartition("@")[2].lower() if colon and "/" not in head else ""


def public_hosts() -> frozenset[str]:
    """Return the hostnames of the code hosts that fai-core defines."""
    return code_hosts.public_hostnames()
