"""The issue trackers that fai-core defines.

Overlay packages register under the same entry point group as core.
So ``fai_core.discover`` returns an issue tracker an overlay adds, and prompts
uses it with no edit.
"""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING

import fai_core
from fai_core import IssueTracker

if TYPE_CHECKING:
    from collections.abc import Callable


@cache
def _load_installed() -> dict[str, type[IssueTracker]]:
    return {d.name: d for d in fai_core.discover() if issubclass(d, IssueTracker)}


def load(
    discover: Callable[[], tuple[type[fai_core.Definition], ...]] | None = None,
) -> dict[str, type[IssueTracker]]:
    """Map each issue tracker name to its class, overlay classes included.

    Without ``discover``, the installed issue trackers are found once per process.

    Returns:
        The issue tracker classes, keyed by name.
    """
    if discover is None:
        return dict(_load_installed())
    return {d.name: d for d in discover() if issubclass(d, IssueTracker)}


def get(name: str) -> type[IssueTracker]:
    """Find an issue tracker by name.

    Returns:
        The issue tracker class.

    Raises:
        KeyError: No issue tracker has this name.
    """
    found = load()
    if name not in found:
        known = ", ".join(sorted(found))
        raise KeyError(f"unknown issue tracker {name!r}, known: {known}")
    return found[name]


def names() -> tuple[str, ...]:
    """List the issue tracker names.

    Returns:
        Every issue tracker name, sorted.
    """
    return tuple(sorted(load()))
