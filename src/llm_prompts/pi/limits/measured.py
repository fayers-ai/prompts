"""Keeps the ``measured`` key that pi-context writes into ``forks.json``."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


def keep_measured(path: Path, content: str) -> str:
    """Add the ``measured`` key of the ``forks.json`` at ``path`` to ``content``.

    Args:
        path: The installed ``forks.json``, which may be missing or invalid.
        content: The new ``forks.json`` content.

    Returns:
        ``content``, with the old ``measured`` value when ``path`` has one.
    """
    try:
        measured = json.loads(path.read_text(encoding="utf-8")).get("measured")
    except (OSError, ValueError, AttributeError):
        return content
    if measured is None:
        return content
    return json.dumps({**json.loads(content), "measured": measured})
