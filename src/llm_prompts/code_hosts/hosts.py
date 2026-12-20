"""The code hosts that fai-core defines: hostnames, URLs and remote matching."""

from __future__ import annotations

from typing import TYPE_CHECKING

import fai_core
from fai_core import CodeHost, CodeHostName

if TYPE_CHECKING:
    from collections.abc import Callable


def load(
    discover: Callable[[], tuple[type[fai_core.Definition], ...]] | None = None,
) -> tuple[type[CodeHost], ...]:
    """Return each code host class, overlay classes included.

    Without ``discover``, the installed definitions are found.
    """
    found = (discover or fai_core.discover)()
    return tuple(d for d in found if issubclass(d, CodeHost))


def named(name: CodeHostName) -> type[CodeHost]:
    """Return the shipped code host called ``name``.

    Raises:
        fai_core.UnknownDefinitionError: No code host has that name.
    """
    return fai_core.get(CodeHost, name)


def public_hostnames(
    discover: Callable[[], tuple[type[fai_core.Definition], ...]] | None = None,
) -> frozenset[str]:
    """Return every hostname of every code host."""
    return frozenset(h for host in load(discover) for h in host.hostnames)
