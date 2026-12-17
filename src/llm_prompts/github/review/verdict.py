"""Read a review agent's reply: whether it is clean and how many findings it defers."""

from __future__ import annotations

import re

CLEAN_VERDICT = re.compile(r"\A\s*OUTCOME[^\n]*\nCLEAN[ \t\r]*(?:\n|\Z)")
NUMBERED_FINDING = re.compile(r"^\s*\d+[.)]", re.MULTILINE)
DEFERRED_LINE = re.compile(r"^[ \t]*DEFERRED:(.*)$", re.MULTILINE)
FINDING_LOCATION = re.compile(r"\S+:\d+")


def is_clean(reply: str) -> bool:
    """Return whether ``reply`` starts with an OUTCOME line then a CLEAN line.

    A numbered finding anywhere in ``reply`` makes it not clean.
    """
    return bool(CLEAN_VERDICT.search(reply)) and not NUMBERED_FINDING.search(reply)


def deferred_count(reply: str) -> int:
    """Return the findings on ``reply``'s DEFERRED lines.

    Counts one per ``file:line``, or one for a line without any.
    """
    return sum(
        max(1, len(FINDING_LOCATION.findall(items)))
        for items in DEFERRED_LINE.findall(reply)
        if items.strip()
    )
