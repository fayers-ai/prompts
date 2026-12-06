"""Put a fake `just` on PATH for hosts that have none."""

from __future__ import annotations

import os
from pathlib import Path
import shlex
import shutil
import sys

import pytest


@pytest.fixture
def fake_just(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Put a fake `just` ahead of any real one on PATH."""
    bin_dir = tmp_path / "just-bin"
    bin_dir.mkdir()
    just = bin_dir / "just"
    script = Path(__file__).parent / "fake_just.py"
    just.write_text(
        f"#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(script))} "
        '"$@"\n',
        encoding="utf-8",
    )
    just.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")


@pytest.fixture
def just_on_path(request: pytest.FixtureRequest) -> None:
    """Put a fake `just` on PATH when the host has none."""
    if not shutil.which("just"):
        request.getfixturevalue("fake_just")
