"""The frontends that fai-core defines: names and file formats.

Overlay packages register under the same entry point group as core.
So ``fai_core.discover`` returns the overlay class where one replaces a core
frontend.
"""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING

import fai_core
from fai_core import Frontend

if TYPE_CHECKING:
    from collections.abc import Callable

    from fai_core import FileFormat


@cache
def _load_installed() -> dict[str, type[Frontend]]:
    return {d.name: d for d in fai_core.discover() if issubclass(d, Frontend)}


def load(
    discover: Callable[[], tuple[type[fai_core.Definition], ...]] | None = None,
) -> dict[str, type[Frontend]]:
    """Map each frontend name to its class, overlay classes included.

    Without ``discover``, the installed frontends are found once per process.

    Returns:
        The frontend classes, keyed by name.
    """
    if discover is None:
        return dict(_load_installed())
    return {d.name: d for d in discover() if issubclass(d, Frontend)}


def get(name: str) -> type[Frontend]:
    """Find a frontend by name.

    Returns:
        The frontend class. Raises ``KeyError`` for an unknown name.
    """
    return load()[name]


def names() -> tuple[str, ...]:
    """List the frontend names.

    Returns:
        Every frontend name, sorted.
    """
    return tuple(sorted(load()))


def formats(name: str) -> frozenset[FileFormat]:
    """List the file formats a frontend reads.

    Returns:
        The formats of ``name``.
    """
    return get(name).formats
