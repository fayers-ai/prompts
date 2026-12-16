"""Tests that no hook protocol leaks between tests."""

from types import SimpleNamespace
from typing import cast

from cline_hooks.core import protocol
import pytest


@pytest.mark.parametrize("round_", [1, 2])
def test_each_test_starts_without_an_active_protocol(round_: int) -> None:
    assert protocol._active_protocol is None
    # A leak the fixture must undo: set without monkeypatch's own restore.
    leaked = SimpleNamespace(frontend_spec=SimpleNamespace(name="leaked"))
    protocol._active_protocol = cast("protocol.Protocol", leaked)
