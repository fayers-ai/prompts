"""Run a command and print its output only when it fails.

Usage: ``quiet_run.py <command> [args...]``.
"""

from __future__ import annotations

import subprocess
import sys


def main(argv: list[str]) -> int:
    """Run ``argv`` with its output captured and replay that output on a failure.

    Returns:
        The command's exit code.
    """
    ran = subprocess.run(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    if ran.returncode:
        sys.stdout.flush()
        sys.stdout.buffer.write(ran.stdout)
        sys.stdout.buffer.flush()
    return ran.returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
