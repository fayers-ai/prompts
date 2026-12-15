"""Tests for sharing CPU cores between concurrent pytest runs."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from worker_share import (
    SharedScheduling,
    available_cores,
    blocking_stdio,
    register_run,
    release_run,
    run_with_share,
    start_workers,
    worker_limit,
)

CORES = 32


@pytest.fixture(autouse=True)
def _no_share_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Drop the share settings the calling test run was started with."""
    monkeypatch.delenv("PYTEST_XDIST_AUTO_NUM_WORKERS", raising=False)
    monkeypatch.delenv("TEST_CORES", raising=False)


_HOLD_LOCK = """
import fcntl, sys
handle = open(sys.argv[1], "w")
fcntl.flock(handle, fcntl.LOCK_EX)
print("locked", flush=True)
sys.stdin.read()
"""


def test_a_single_run_uses_every_core(tmp_path: Path) -> None:
    register_run(tmp_path, os.getpid())
    assert worker_limit(tmp_path, CORES) == CORES


def test_the_cores_are_split_by_the_active_runs(tmp_path: Path) -> None:
    register_run(tmp_path, os.getpid())
    register_run(tmp_path, os.getppid())
    assert worker_limit(tmp_path, CORES) == CORES // 2


def test_auto_workers_start_at_the_runs_share(tmp_path: Path) -> None:
    register_run(tmp_path, os.getppid())
    assert start_workers(tmp_path, CORES) == CORES // 2


def test_auto_workers_follow_pytest_xdist_auto_num_workers_when_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTEST_XDIST_AUTO_NUM_WORKERS", "3")
    assert start_workers(tmp_path, CORES) == 3


def test_the_share_never_drops_below_two(tmp_path: Path) -> None:
    register_run(tmp_path, os.getpid())
    register_run(tmp_path, os.getppid())
    assert worker_limit(tmp_path, 2) == 2


def test_a_leftover_file_with_no_lock_no_longer_counts_and_is_removed(
    tmp_path: Path,
) -> None:
    register_run(tmp_path, os.getpid())
    (tmp_path / str(os.getppid())).touch()
    assert worker_limit(tmp_path, CORES) == CORES
    assert [p.name for p in tmp_path.iterdir()] == [str(os.getpid())]


def test_a_file_that_is_not_a_run_is_skipped(tmp_path: Path) -> None:
    register_run(tmp_path, os.getpid())
    (tmp_path / "notes").touch()
    assert worker_limit(tmp_path, CORES) == CORES
    assert (tmp_path / "notes").exists()


@pytest.mark.real_io
def test_a_run_in_another_process_counts_until_it_ends(tmp_path: Path) -> None:
    register_run(tmp_path, os.getpid())
    other = tmp_path / "1"
    process = subprocess.Popen(
        [sys.executable, "-c", _HOLD_LOCK, str(other)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert process.stdout and process.stdout.readline() == "locked\n"
    assert worker_limit(tmp_path, CORES) == CORES // 2
    process.communicate("")
    assert worker_limit(tmp_path, CORES) == CORES


def test_the_cores_are_those_the_process_may_run_on() -> None:
    expected = (
        len(os.sched_getaffinity(0))
        if hasattr(os, "sched_getaffinity")
        else os.cpu_count()
    )
    assert available_cores() == expected


@pytest.mark.real_io
def test_a_command_runs_with_its_share_of_test_cores(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("TEST_CORES", "8")
    monkeypatch.setattr("worker_share.available_cores", lambda: 8)
    register_run(tmp_path, os.getppid())
    command = [sys.executable, "-c", "import sys; print(sys.argv[1])", "{share}"]
    assert run_with_share(command, tmp_path) == 0
    assert capfd.readouterr().out == "4\n"
    assert [p.name for p in tmp_path.iterdir()] == [str(os.getppid())]


def test_releasing_frees_the_share(tmp_path: Path) -> None:
    register_run(tmp_path, os.getpid())
    release_run(tmp_path, os.getpid())
    assert list(tmp_path.iterdir()) == []


def test_only_as_many_workers_get_tests_as_the_share_allows(tmp_path: Path) -> None:
    config = MagicMock()
    config.getvalue.return_value = ["4*popen"]
    scheduler = SharedScheduling(config)
    scheduler.run_dir, scheduler.cores = tmp_path, 4
    register_run(tmp_path, os.getpid())
    register_run(tmp_path, os.getppid())
    nodes = [MagicMock(shutting_down=False) for _ in range(4)]
    for node in nodes:
        scheduler.add_node(node)
    scheduler.pending[:] = range(40)
    scheduler.check_schedule()
    assert [bool(scheduler.node2pending[node]) for node in nodes] == [
        True,
        True,
        False,
        False,
    ]


def test_a_minimum_run_count_splits_the_cores_before_other_runs_register(
    tmp_path: Path,
) -> None:
    register_run(tmp_path, os.getpid())
    assert worker_limit(tmp_path, CORES, min_runs=2) == CORES // 2
    register_run(tmp_path, os.getppid())
    assert worker_limit(tmp_path, CORES, min_runs=2) == CORES // 2


def test_a_stream_on_a_non_blocking_pipe_writes_past_a_full_buffer() -> None:
    read_fd, write_fd = os.pipe()
    os.set_blocking(write_fd, False)
    received = bytearray()

    def read_slowly() -> None:
        time.sleep(0.2)
        while chunk := os.read(read_fd, 65536):
            received.extend(chunk)

    reader = threading.Thread(target=read_slowly, daemon=True)
    reader.start()
    text = "x" * (1 << 20)
    try:
        with open(write_fd, "w", encoding="utf-8", closefd=False) as original:
            stream = blocking_stdio(original)
            stream.write(text)
            stream.flush()
    finally:
        os.close(write_fd)
    reader.join()
    os.close(read_fd)

    assert received.decode() == text


@pytest.mark.real_io
def test_a_pytest_run_with_piped_output_prints_its_summary() -> None:
    ran = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:testmon",
            "-p",
            "no:cacheprovider",
            "tests/slot/test_run_slot.py::test_a_taken_slot_frees_up_when_its_holder_closes",
        ],
        cwd=Path(__file__).parent.parent,
        capture_output=True,
        text=True,
        check=False,
    )

    assert "1 passed" in ran.stdout


@pytest.mark.real_io
def test_runs_under_different_tmpdirs_share_one_run_dir(tmp_path: Path) -> None:
    code = "import worker_share; print(worker_share.RUN_DIR)"
    dirs = set()
    for name in ("a", "b"):
        tmp = tmp_path / name
        tmp.mkdir()
        out = subprocess.run(
            [sys.executable, "-c", code],
            cwd=Path(__file__).parent,
            env={**os.environ, "TMPDIR": str(tmp)},
            capture_output=True,
            text=True,
            check=True,
        )
        dirs.add(out.stdout.strip())
    assert len(dirs) == 1
    assert not next(iter(dirs)).startswith(str(tmp_path))


def test_a_run_dir_that_is_a_link_is_refused(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir(mode=0o700)
    link = tmp_path / "runs"
    link.symlink_to(target)
    with pytest.raises(PermissionError):
        register_run(link, os.getpid())


@pytest.mark.parametrize("existing_mode", [None, 0o755])
def test_a_run_dir_ends_up_private(tmp_path: Path, existing_mode: int | None) -> None:
    run_dir = tmp_path / "runs"
    if existing_mode is not None:
        run_dir.mkdir()
        run_dir.chmod(existing_mode)
    register_run(run_dir, os.getpid())
    assert run_dir.stat().st_mode & 0o777 == 0o700


@pytest.mark.real_io
def test_run_dir_env_gives_a_session_its_own_run_dir(tmp_path: Path) -> None:
    out = subprocess.run(
        [sys.executable, "-c", "import worker_share; print(worker_share.RUN_DIR)"],
        cwd=Path(__file__).parent,
        env={**os.environ, "LLM_PROMPTS_RUN_DIR": str(tmp_path / "mine")},
        capture_output=True,
        text=True,
        check=True,
    )
    assert out.stdout.strip() == str(tmp_path / "mine")
