"""Keep cline-hooks state files out of the data dir that parallel test workers share."""

from __future__ import annotations

from typing import TYPE_CHECKING

from cline_hooks.settings import load_settings
from cline_hooks.state.paths import get_data_dir
import pytest

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


@pytest.fixture(autouse=True)
def isolated_cline_hooks_data_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """Point the cline-hooks data dir at a per-test temporary dir."""
    monkeypatch.setenv("CLINE_HOOKS_DATA_DIR", str(tmp_path / "cline-hooks-data"))
    load_settings.cache_clear()
    get_data_dir.cache_clear()
    yield
    load_settings.cache_clear()
    get_data_dir.cache_clear()
