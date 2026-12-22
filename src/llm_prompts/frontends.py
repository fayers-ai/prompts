"""The frontends that fai-core defines: names and file formats.

Overlay packages register under the same entry point group as core.
So ``fai_core.discover`` returns the overlay class where one replaces a core
frontend.
"""

from __future__ import annotations

from functools import cache
import json
import os
from typing import TYPE_CHECKING

import fai_core
from fai_core import Frontend

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from fai_core import FileFormat

TEST_FRONTENDS_ENV = "LLM_PROMPTS_TEST_FRONTENDS"
"""The variable that registers test copies of a frontend for a subprocess too."""


@cache
def _load_installed() -> dict[str, type[Frontend]]:
    return {d.name: d for d in fai_core.discover() if issubclass(d, Frontend)}


def copy_frontend(
    like: type[Frontend], name: str, overrides: Mapping[str, object]
) -> type[Frontend]:
    """Build a copy of ``like`` under ``name``, as a direct ``Frontend`` subclass.

    The copy holds what the class body of ``like`` sets. Its capabilities default
    to those of ``like`` minus the ones ``Frontend`` derives from the other facts.
    Each override replaces its fact before the class is built. A ``capabilities``
    override is the final value, with no derived capability added.

    Returns:
        The copy.

    Raises:
        TypeError: If an override names something that is not a fact of ``like``.
    """
    if unknown := sorted(key for key in overrides if not hasattr(like, key)):
        msg = f"{like.name} has no fact named {', '.join(unknown)}"
        raise TypeError(msg)
    body = {key: value for key, value in vars(like).items() if not key.startswith("__")}
    probe: type[Frontend] = type(
        "Probe",
        (Frontend,),
        {**body, "name": name, "capabilities": frozenset(), "code_mode_env": None},
    )
    attrs = {
        **body,
        **overrides,
        "name": name,
        "capabilities": like.capabilities - probe.capabilities,
    }
    copy: type[Frontend] = type(f"{like.__name__}Copy", (Frontend,), attrs)
    if "capabilities" in overrides:
        copy.capabilities = overrides["capabilities"]  # type: ignore[assignment]
    return copy


def add_copy_spec(
    spec: str, name: str, like: str, overrides: Mapping[str, object]
) -> str:
    """Add one copy to the value of ``TEST_FRONTENDS_ENV``.

    Returns:
        The new value, naming the copy and the frontend it copies.

    Raises:
        TypeError: If an override value is not JSON.
    """
    entries = json.loads(spec) if spec else []
    encoded = {
        key: sorted(value)
        if key == "capabilities" and isinstance(value, frozenset)
        else value
        for key, value in overrides.items()
    }
    return json.dumps([*entries, [name, like, encoded]])


@cache
def _load_copies(spec: str) -> dict[str, type[Frontend]]:
    found: dict[str, type[Frontend]] = {}
    known = dict(_load_installed())
    for name, like, encoded in json.loads(spec) if spec else []:
        overrides = {
            key: frozenset(map(fai_core.FrontendCapability, value))
            if key == "capabilities"
            else value
            for key, value in encoded.items()
        }
        known[name] = found[name] = copy_frontend(known[like], name, overrides)
    return found


def load(
    discover: Callable[[], tuple[type[fai_core.Definition], ...]] | None = None,
) -> dict[str, type[Frontend]]:
    """Map each frontend name to its class, overlay classes included.

    Without ``discover``, the installed frontends are found once per process.
    The test copies that ``TEST_FRONTENDS_ENV`` names are added to them.

    Returns:
        The frontend classes, keyed by name.
    """
    if discover is None:
        return {
            **_load_installed(),
            **_load_copies(os.environ.get(TEST_FRONTENDS_ENV, "")),
        }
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


def source_dir(root: Path, frontend: type[Frontend]) -> Path:
    """Find the folder under a prompts root that holds a frontend's sources.

    Returns:
        ``root / frontend.name``. Nothing is created on disk.
    """
    return root / frontend.name
