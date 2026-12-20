"""Run a command whose timeout stops it with SIGTERM first, so git removes its locks."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import time
from typing import Any

TERMINATE_GRACE_SECONDS = 5


def run(
    argv: list[str],
    *,
    timeout: float,
    stdin_text: str | bytes | None = None,
    env: dict[str, str] | None = None,
    text: bool = False,
) -> subprocess.CompletedProcess[Any]:
    """Run ``argv`` and capture its output, stopping it gently on timeout.

    After ``timeout`` the command gets SIGTERM and a short grace period, then
    SIGKILL. The signal goes to the whole process group, so child git commands such
    as the ``git merge`` under ``git pull`` also remove their locks.
    ``subprocess.run`` sends SIGKILL at once, which leaves a git ``index.lock``
    behind.

    Returns:
        The finished process.

    Raises:
        subprocess.TimeoutExpired: The command ran past ``timeout`` and was stopped.
    """
    with subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL if stdin_text is None else subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        text=text,
        errors="surrogateescape" if text else None,
        start_new_session=True,
    ) as process:
        try:
            stdout, stderr = process.communicate(stdin_text, timeout=timeout)
        except subprocess.TimeoutExpired as expired:
            _signal_group(process, signal.SIGTERM)
            try:
                process.wait(timeout=TERMINATE_GRACE_SECONDS)
            except subprocess.TimeoutExpired:
                _signal_group(process, signal.SIGKILL)
                process.wait()
            _await_group_exit(process)
            raise subprocess.TimeoutExpired(argv, timeout) from expired
        return subprocess.CompletedProcess(argv, process.returncode, stdout, stderr)


def _await_group_exit(process: subprocess.Popen[Any]) -> None:
    """Wait for the group to exit so child git removes its lock, then SIGKILL."""
    deadline = time.monotonic() + TERMINATE_GRACE_SECONDS
    while _group_alive(process) and time.monotonic() < deadline:
        time.sleep(0.01)
    _signal_group(process, signal.SIGKILL)


def _group_alive(process: subprocess.Popen[Any]) -> bool:
    try:
        os.killpg(process.pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _signal_group(process: subprocess.Popen[Any], sig: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, sig)
