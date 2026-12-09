"""Give each test process its own temp root, removed when the process exits or is terminated. A killed run's root is swept by the next run."""

from __future__ import annotations

import atexit
import os
import shutil
import re
import signal
import tempfile
import time
from pathlib import Path

PREFIX = "llm-prompts-tests-"
MAX_AGE_SECONDS = 24 * 60 * 60
_OWNER_PID = re.compile(re.escape(PREFIX) + r"(\d+)-")


def _is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def sweep_stale_temp_roots(base: str, *, now: float | None = None) -> None:
    """Remove temp roots under `base` whose owning process is gone, or that are older than a day."""
    now = time.time() if now is None else now
    for path in Path(base).glob(f"{PREFIX}*"):
        match = _OWNER_PID.match(path.name)
        try:
            old = now - path.stat().st_mtime > MAX_AGE_SECONDS
        except OSError:
            continue
        if old or (match and not _is_alive(int(match.group(1)))):
            shutil.rmtree(path, ignore_errors=True)


def isolate_temp_root() -> Path:
    """Point tempfile and child processes at a new temp root that this process removes on exit."""
    sweep_stale_temp_roots(tempfile.gettempdir())
    root = tempfile.mkdtemp(prefix=f"{PREFIX}{os.getpid()}-")
    os.environ["TMPDIR"] = tempfile.tempdir = root
    atexit.register(shutil.rmtree, root, ignore_errors=True)

    def remove_root_and_reraise(signum: int, _frame: object) -> None:
        shutil.rmtree(root, ignore_errors=True)
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)

    for signum in (signal.SIGTERM, signal.SIGHUP):
        if signal.getsignal(signum) is signal.SIG_DFL:
            signal.signal(signum, remove_root_and_reraise)
    return Path(root)
