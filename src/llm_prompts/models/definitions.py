"""The models that fai-core defines.

Overlay packages register under the same entry point group as core.
So ``fai_core.discover`` returns a model an overlay adds, and prompts uses
it with no edit.
"""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING

import fai_core
from fai_core import Model

if TYPE_CHECKING:
    from collections.abc import Callable


@cache
def _load_installed() -> dict[str, type[Model]]:
    return {d.name: d for d in fai_core.discover() if issubclass(d, Model)}


def load(
    discover: Callable[[], tuple[type[fai_core.Definition], ...]] | None = None,
) -> dict[str, type[Model]]:
    """Map each model name to its class, overlay classes included.

    Without ``discover``, the installed models are found once per process.

    Returns:
        The model classes, keyed by name.
    """
    if discover is None:
        return dict(_load_installed())
    return {d.name: d for d in discover() if issubclass(d, Model)}


def get(name: str) -> type[Model]:
    """Find a model by name.

    Returns:
        The model class.

    Raises:
        KeyError: No model has this name.
    """
    systems = load()
    if name not in systems:
        known = ", ".join(sorted(systems))
        raise KeyError(f"unknown model {name!r}, known: {known}")
    return systems[name]


def names() -> tuple[str, ...]:
    """List the model names.

    Returns:
        Every model name, sorted.
    """
    return tuple(sorted(load()))
