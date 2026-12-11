from __future__ import annotations

import errno
import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import time
from typing import TYPE_CHECKING

import pytest
import run_slot

if TYPE_CHECKING:
    from pathlib import Path

_HEAVY = re.compile(
    r"uv run (mypy|pytest)|pnpm type-check|node --test --test-concurrency|\{\{just_executable\}\} _full"
)
_UNDER_SLOT = re.compile(r"(\w+=\S*\s+)*\{\{slot\}\} .*")


def test_a_taken_slot_frees_up_when_its_holder_closes(tmp_path: Path) -> None:
    first = run_slot.try_slot(tmp_path, 1)
    assert first is not None
    assert run_slot.try_slot(tmp_path, 1) is None
    os.close(first)
    assert run_slot.try_slot(tmp_path, 1) is not None


@pytest.mark.real_io
def test_heavy_recipes_run_their_heavy_command_under_the_slot() -> None:
    recipes = json.loads(
        subprocess.check_output(["just", "--dump", "--dump-format", "json"])
    )["recipes"]
    checked = 0
    for name, recipe in recipes.items():
        for line in recipe["body"]:
            text = "".join(
                p if isinstance(p, str) else "{{" + p[0][1] + "}}" for p in line
            )
            if match := _HEAVY.search(text):
                assert _UNDER_SLOT.fullmatch(text[: match.start()]), (name, text)
                checked += 1
    assert checked == 6


def test_a_slot_dir_that_cannot_be_made_runs_without_a_slot(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("")
    with pytest.raises(OSError, match=r"Not a directory|exist"):
        run_slot.try_slot(blocker / "slots", 1)


def test_a_non_contention_lock_error_is_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_fd: int, _op: int) -> None:
        raise OSError(errno.ENOLCK, "no locks")

    monkeypatch.setattr(fcntl, "flock", broken)
    with pytest.raises(OSError, match="no locks"):
        run_slot.try_slot(tmp_path, 1)


@pytest.mark.parametrize("value", ["0", "-2", "many", ""])
def test_a_bad_slot_count_falls_back_to_the_default(
    value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_PROMPTS_RUN_SLOTS", value)
    monkeypatch.setattr(os, "cpu_count", lambda: 32)
    assert run_slot.slot_count() == 2


@pytest.mark.real_io
def test_main_runs_without_a_slot_when_the_slot_dir_is_unusable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("")
    monkeypatch.setattr(run_slot, "SLOT_DIR", blocker / "slots")
    monkeypatch.delenv(run_slot.HELD_ENV, raising=False)
    assert run_slot.main([sys.executable, "-c", "raise SystemExit(7)"]) == 7


@pytest.mark.real_io
def test_main_skips_the_wait_inside_a_held_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = run_slot.try_slot(tmp_path, 1)
    assert held is not None
    monkeypatch.setattr(run_slot, "SLOT_DIR", tmp_path)
    monkeypatch.setenv("LLM_PROMPTS_RUN_SLOTS", "1")
    monkeypatch.setenv(run_slot.HELD_ENV, "1")
    assert run_slot.main([sys.executable, "-c", "raise SystemExit(3)"]) == 3
    os.close(held)


@pytest.mark.real_io
def test_main_waits_for_a_free_slot_and_marks_the_child_as_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = run_slot.try_slot(tmp_path, 1)
    assert held is not None
    monkeypatch.setattr(run_slot, "SLOT_DIR", tmp_path)
    monkeypatch.setenv("LLM_PROMPTS_RUN_SLOTS", "1")
    monkeypatch.delenv(run_slot.HELD_ENV, raising=False)
    sleeps: list[float] = []

    def free_the_slot(seconds: float) -> None:
        sleeps.append(seconds)
        os.close(held)

    monkeypatch.setattr(run_slot, "_sleep", free_the_slot)
    code = f"import os; raise SystemExit(0 if os.environ[{run_slot.HELD_ENV!r}] == '1' else 1)"
    assert run_slot.main([sys.executable, "-c", code]) == 0
    assert sleeps == [1]


@pytest.mark.real_io
def test_a_signal_to_the_wrapper_reaches_the_child(tmp_path: Path) -> None:
    ready = tmp_path / "ready"
    child = (
        "import pathlib, signal, sys, time\n"
        "signal.signal(signal.SIGTERM, lambda *_: sys.exit(42))\n"
        f"pathlib.Path({str(ready)!r}).write_text('x')\n"
        "time.sleep(30)\n"
    )
    env = {**os.environ, "HOME": str(tmp_path)}
    wrapper = subprocess.Popen(
        [sys.executable, run_slot.__file__, sys.executable, "-c", child], env=env
    )
    for _ in range(100):
        if ready.exists():
            break
        time.sleep(0.1)
    assert ready.exists()
    wrapper.send_signal(signal.SIGTERM)
    assert wrapper.wait(timeout=10) == 42
