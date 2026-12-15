from __future__ import annotations

from pathlib import Path
import subprocess
import sys

import pytest

SCRIPT = Path(__file__).parent / "quiet_run.py"


def _run(code: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.real_io
def test_a_passing_command_prints_nothing() -> None:
    ran = _run("print('noise'); import sys; print('more', file=sys.stderr)")
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", "")


@pytest.mark.real_io
def test_a_failing_command_prints_its_output_and_keeps_its_exit_code() -> None:
    ran = _run("import sys; print('boom'); print('bad', file=sys.stderr); sys.exit(3)")
    assert ran.returncode == 3
    assert "boom" in ran.stdout
    assert "bad" in ran.stdout
