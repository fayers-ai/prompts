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


def test_scripts_copies_the_children_into_the_ev_dir(tmp_path: Path) -> None:
    """The scripts command copies both children, ignores them and prints the dir."""
    plan = tmp_path.resolve() / "plan"
    plan.mkdir()
    for _ in range(2):
        done = subprocess.run(
            [sys.executable, str(_FOCUS), "scripts", str(plan)],
            check=True,
            capture_output=True,
            text=True,
        )
        assert done.stdout.strip() == str(plan / ".ev")
    skill = _FOCUS.parent
    for source, name in (
        ("build-wave.js", "build-wave.js"),
        ("flows/land-wave.js", "land-wave.js"),
    ):
        assert (plan / ".ev" / name).read_bytes() == (skill / source).read_bytes()
    assert (plan / ".ev" / ".gitignore").read_text(encoding="utf-8").strip() == "*"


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
