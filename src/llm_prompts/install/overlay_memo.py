"""Memo of the overlay directories, so one block discovers them once."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from pathlib import Path

memo: dict[str, list[Path] | None] = {"paths": None}


@contextlib.contextmanager
def memoized(discover: Callable[..., list[Path]]) -> Generator[None, None, None]:
    """Discover the overlay directories once for the whole block."""
    previous = memo["paths"]
    memo["paths"] = discover(quiet=True)
    try:
        yield
    finally:
        memo["paths"] = previous
