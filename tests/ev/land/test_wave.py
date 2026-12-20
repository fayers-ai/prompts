"""Tests for the eagle-vision scout runner command."""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

from conftest import skill_script_path
import pytest

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.real_io

_FOCUS = skill_script_path("eagle-vision", "focus.py")


def test_scout_prints_pre_fail_when_the_upstream_sync_conflicts(tmp_path: Path) -> None:
    """A conflict in a repo's upstream sync stops the wave before any node runs."""
    plan = tmp_path.resolve() / "plan"
    for args in (["init"], ["add", "alpha"]):
        subprocess.run(
            [sys.executable, str(_FOCUS), args[0], str(plan), *args[1:]],
            check=True,
            capture_output=True,
        )
    (plan / "build.sh").write_text(
        'ev_upstream_sync() { echo "CONFLICT in $1"; return 1; }\n'
    )
    scout = subprocess.run(
        [
            sys.executable,
            str(_FOCUS),
            "scout",
            str(plan),
            "--wave",
            "1",
            "--stamp",
            "t",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert "PRE_FAIL . " in scout.stdout
    assert "NODE alpha notready todo" in scout.stdout
    assert scout.stdout.splitlines()[-1] == "SCOUT_END"
