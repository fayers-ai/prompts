"""The code review systems that fai-core defines.

Overlay packages register under the same entry point group as core.
So ``fai_core.discover`` returns a code review system an overlay adds, and prompts uses
it with no edit.
"""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING

import fai_core
from fai_core import CodeReview

if TYPE_CHECKING:
    from collections.abc import Callable


@cache
def _load_installed() -> dict[str, type[CodeReview]]:
    return {d.name: d for d in fai_core.discover() if issubclass(d, CodeReview)}


def load(
    discover: Callable[[], tuple[type[fai_core.Definition], ...]] | None = None,
) -> dict[str, type[CodeReview]]:
    """Map each code review system name to its class, overlay classes included.

    Without ``discover``, the installed code review systems are found once per process.

    Returns:
        The code review system classes, keyed by name.
    """
    if discover is None:
        return dict(_load_installed())
    return {d.name: d for d in discover() if issubclass(d, CodeReview)}


def get(name: str) -> type[CodeReview]:
    """Find a code review system by name.

    Returns:
        The code review system class.

    Raises:
        KeyError: No code review system has this name.
    """
    systems = load()
    if name not in systems:
        known = ", ".join(sorted(systems))
        raise KeyError(f"unknown code review system {name!r}, known: {known}")
    return systems[name]


def names() -> tuple[str, ...]:
    """List the code review system names.

    Returns:
        Every code review system name, sorted.
    """
    return tuple(sorted(load()))
