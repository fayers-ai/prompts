"""Run one shard of the tests, picked by ``TEST_SHARD`` as ``<index>/<count>``."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING
import zlib

if TYPE_CHECKING:
    import pytest


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Deselect the tests outside this run's shard."""
    if not (spec := os.environ.get("TEST_SHARD")):
        return
    index, count = (int(part) for part in spec.split("/"))
    keep: list[pytest.Item] = []
    drop: list[pytest.Item] = []
    for item in items:
        in_shard = zlib.crc32(item.nodeid.encode()) % count + 1 == index
        (keep if in_shard else drop).append(item)
    config.hook.pytest_deselected(items=drop)
    items[:] = keep
