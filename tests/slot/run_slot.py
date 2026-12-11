from __future__ import annotations

import fcntl
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

HELD_ENV = "LLM_PROMPTS_RUN_SLOT_HELD"
_sleep = time.sleep
SLOT_DIR = Path.home() / ".cache" / "llm-prompts-run-slots"


def try_slot(slot_dir: Path, count: int) -> int | None:
    """Lock a free slot.

    Args:
        slot_dir: Directory that holds the slot files.
        count: Number of slots.

    Returns:
        The descriptor of the locked slot, or None when all are taken.

    Raises:
        OSError: The slot files cannot be used, so the caller can run without one.
    """
    slot_dir.mkdir(parents=True, exist_ok=True)
    for number in range(count):
        fd = os.open(slot_dir / f"slot-{number}", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
        except OSError:
            os.close(fd)
            raise
        else:
            return fd
    return None


def slot_count() -> int:
    """Count the slots.

    Returns:
        ``LLM_PROMPTS_RUN_SLOTS`` when it is a positive number, else one per 16 cores.
    """
    try:
        wanted = int(os.environ.get("LLM_PROMPTS_RUN_SLOTS", ""))
    except ValueError:
        wanted = 0
    return wanted if wanted > 0 else (os.cpu_count() or 1) // 16 or 1


def wait_for_slot() -> int | None:
    """Wait for a free slot.

    Returns:
        The slot descriptor, or None when slots cannot be used, so the run goes ahead without one.
    """
    count = slot_count()
    try:
        while (fd := try_slot(SLOT_DIR, count)) is None:
            _sleep(1)
    except OSError as error:
        sys.stderr.write(f"run_slot: running without a slot: {error}\n")
        return None
    return fd


def main(argv: list[str]) -> int:
    slot_fd = None if os.environ.get(HELD_ENV) else wait_for_slot()
    env = {**os.environ, HELD_ENV: "1"}
    child = subprocess.Popen(argv, env=env)
    for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, lambda received, _frame: child.send_signal(received))
    code = child.wait()
    if slot_fd is not None:
        os.close(slot_fd)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
