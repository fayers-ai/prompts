"""Patch a name of the contribute package in every module that looks it up."""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
import sys
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

if TYPE_CHECKING:
    from collections.abc import Generator

    import pytest

_PACKAGE = "llm_prompts.github.contribute"


def _holders(name: str) -> list[Any]:
    return [
        module
        for module_name, module in sorted(sys.modules.items())
        if module is not None
        and (module_name == _PACKAGE or module_name.startswith(f"{_PACKAGE}."))
        and hasattr(module, name)
    ]


@contextmanager
def patch_contribute(name: str, new: Any = None, **kwargs: Any) -> Generator[Any]:
    """Replace ``name`` in every contribute module that has it.

    Yields:
        ``new``, else a mock built from ``kwargs``.
    """
    replacement = MagicMock(**kwargs) if new is None else new
    with ExitStack() as stack:
        for module in _holders(name):
            stack.enter_context(patch.object(module, name, replacement))
        yield replacement


def set_contribute(monkeypatch: pytest.MonkeyPatch, name: str, value: Any) -> None:
    """Set ``name`` to ``value`` in every contribute module that has it."""
    for module in _holders(name):
        monkeypatch.setattr(module, name, value)
