"""Tests for the fake `just` that stands in on hosts without it."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

import pytest

from support.just_stub import fake_just

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["fake_just"]


@pytest.mark.real_io
@pytest.mark.usefixtures("fake_just")
def test_the_fake_just_runs_a_default_recipe_and_a_recipe_with_a_parameter(
    tmp_path: Path,
) -> None:
    (tmp_path / "justfile").write_text(
        "default:\n    touch ran\n\nwith ref:\n    echo {{ref}} > got\n",
        encoding="utf-8",
    )

    for argv in (["just"], ["just", "with", "abc"]):
        subprocess.run(argv, cwd=tmp_path, check=True)

    assert (tmp_path / "ran").exists()
    assert (tmp_path / "got").read_text(encoding="utf-8") == "abc\n"
