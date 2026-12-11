from __future__ import annotations

import fcntl
import os
from pathlib import Path
import subprocess
import sys
import time

HELD_ENV = "LLM_PROMPTS_RUN_SLOT_HELD"
SLOT_DIR = Path.home() / ".cache" / "llm-prompts-run-slots"


def try_slot(slot_dir: Path, count: int) -> int | None:
    slot_dir.mkdir(parents=True, exist_ok=True)
    for number in range(count):
        fd = os.open(slot_dir / f"slot-{number}", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
        else:
            return fd
    return None


def main(argv: list[str]) -> int:
    cores = (os.cpu_count() or 1) // 16 or 1
    count = int(os.environ.get("LLM_PROMPTS_RUN_SLOTS") or cores)
    while not os.environ.get(HELD_ENV) and try_slot(SLOT_DIR, count) is None:
        time.sleep(1)
    env = {**os.environ, HELD_ENV: "1"}
    return subprocess.run(argv, env=env, check=False).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
