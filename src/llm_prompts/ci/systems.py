"""The CI systems that fai-core defines.

Overlay packages register under the same entry point group as core.
So ``fai_core.discover`` returns a CI system an overlay adds, and prompts uses
it with no edit.
"""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING

import fai_core
from fai_core import CI

if TYPE_CHECKING:
    from collections.abc import Callable


@cache
def _load_installed() -> dict[str, type[CI]]:
    return {d.name: d for d in fai_core.discover() if issubclass(d, CI)}


def load(
    discover: Callable[[], tuple[type[fai_core.Definition], ...]] | None = None,
) -> dict[str, type[CI]]:
    """Map each CI system name to its class, overlay classes included.

    Without ``discover``, the installed CI systems are found once per process.

    Returns:
        The CI system classes, keyed by name.
    """
    if discover is None:
        return dict(_load_installed())
    return {d.name: d for d in discover() if issubclass(d, CI)}


def get(name: str) -> type[CI]:
    """Find a CI system by name.

    Returns:
        The CI system class.

    Raises:
        KeyError: No CI system has this name.
    """
    systems = load()
    if name not in systems:
        known = ", ".join(sorted(systems))
        raise KeyError(f"unknown CI system {name!r}, known: {known}")
    return systems[name]


def names() -> tuple[str, ...]:
    """List the CI system names.

    Returns:
        Every CI system name, sorted.
    """
    return tuple(sorted(load()))
