"""Tests for the test shard selection."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from support.run.shard import pytest_collection_modifyitems

if TYPE_CHECKING:
    import pytest

SHARDS = 3


@dataclass
class _Item:
    nodeid: str


class _Config:
    def __init__(self) -> None:
        self.deselected: list[_Item] = []
        self.hook = self

    def pytest_deselected(self, items: list[_Item]) -> None:
        self.deselected = items


def _shard(index: int, nodeids: list[str], monkeypatch: pytest.MonkeyPatch) -> set[str]:
    monkeypatch.setenv("TEST_SHARD", f"{index}/{SHARDS}")
    items, config = [_Item(nodeid) for nodeid in nodeids], _Config()
    pytest_collection_modifyitems(config, items)  # type: ignore[arg-type]
    assert len(items) + len(config.deselected) == len(nodeids)
    return {item.nodeid for item in items}


def test_the_shards_run_every_test_exactly_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nodeids = [f"tests/test_x.py::test_{n}" for n in range(300)]
    shards = [_shard(index, nodeids, monkeypatch) for index in range(1, SHARDS + 1)]
    assert sorted(nodeid for shard in shards for nodeid in shard) == sorted(nodeids)
    assert all(shards)
