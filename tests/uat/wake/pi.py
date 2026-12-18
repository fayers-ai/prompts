"""Acceptance flow for the waking ``work-links`` note in pi's chat.

Run it with ``just uat-pi-wake``.

Runs the real pi in a pseudo-terminal against a stub model server and a fake
``fai-prompts`` that streams two pull request snapshots, so it needs no network and
spends no model tokens. A pyte screen reads what pi draws. A failed CI wakes the lead
with a one-line chat entry. A passed CI is a quiet event and shows no entry.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import time
from typing import Any

import pexpect
import pyte

from ..common import home_env, install, stub_server, write_stub_models

REPO = Path(__file__).resolve().parents[3]
TARGET = Path(__file__).stem
PI_BIN = REPO / "node_modules" / ".bin" / TARGET
ROWS, COLS = 40, 140
FRAME_FILE = os.environ.get("UAT_WAKE_FRAMES", "")
WAIT_S = 30
SETTLE_S = 6
PR = "uat/repo#7"
TOOL_CALL = {
    "tool_calls": [
        {
            "index": 0,
            "id": "call_uat",
            "type": "function",
            "function": {
                "name": "work",
                "arguments": json.dumps(
                    {
                        "action": "add",
                        "key": "fix-it",
                        "text": "Fix the build",
                        "ref": PR,
                        "kind": "pr",
                    }
                ),
            },
        }
    ]
}
# What each fake `fai-prompts watch` prints: the first snapshot at once, the second
# after a pause, then it stays open.
FAKE_WATCH = """#!/bin/sh
[ "$1" = watch ] || exit 1
snapshot() {
  printf '{"source":"gh-pr %s","fields":{"state":"OPEN","ci":"%s",' "$1" "$2"
  printf '"draft":"false","head":"abc1234"}}\\n'
}
snapshot "$3" pending
case " $* " in *" --interval "*) sleep 3; snapshot "$3" "$FAKE_CI"; sleep 600;; esac
"""
FAKE_FAIL = "#!/bin/sh\nexit 1\n"


def _write_bin(bin_dir: Path) -> None:
    bin_dir.mkdir()
    for name, text in (("fai-prompts", FAKE_WATCH), ("gh", FAKE_FAIL)):
        path = bin_dir / name
        path.write_text(text, encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IEXEC)


def _frame(screen: pyte.Screen) -> str:
    return "\n".join(line.rstrip() for line in screen.display).rstrip()


def _pump(child: pexpect.spawn[str], stream: pyte.Stream, seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            stream.feed(child.read_nonblocking(65536, timeout=0.3))
        except pexpect.TIMEOUT:
            continue
        except pexpect.EOF:
            return


def _run(env: dict[str, str], home: Path, ci: str) -> tuple[str, list[str]]:
    """Run pi interactively with the fake watch ending in ``ci``.

    Returns:
        The final frame and the screen lines that hold a chat entry about the PR.
    """
    screen = pyte.Screen(COLS, ROWS)
    stream = pyte.Stream(screen)
    child = pexpect.spawn(
        str(PI_BIN),
        ["--model", "uat/stub"],
        env={
            **env,
            "FAKE_CI": ci,
            "TERM": "xterm-256color",
            "COLUMNS": str(COLS),
            "LINES": str(ROWS),
        },
        cwd=str(home),
        dimensions=(ROWS, COLS),
        timeout=WAIT_S,
        encoding="utf-8",
    )
    try:
        _pump(child, stream, 12)
        child.send("hello")
        _pump(child, stream, 1)
        child.send("\x1b[13u")
        _pump(child, stream, WAIT_S if ci == "fail" else SETTLE_S + 4)
        frame = _frame(screen)
    finally:
        child.terminate(force=True)
    return frame, [line for line in frame.splitlines() if "fix-it:" in line]


def main() -> int:
    """Run the flow.

    Returns:
        0 where every check passes, else 1.
    """
    if not PI_BIN.exists():
        print(f"uat-pi-wake: {PI_BIN} is missing. Run pnpm install.", file=sys.stderr)
        return 1
    requests: list[dict[str, Any]] = []
    frames: list[str] = []
    failures: list[str] = []
    for ci, wakes in (("fail", True), ("pass", False)):
        script: list[dict[str, Any]] = [TOOL_CALL]
        server = stub_server(requests, script=script)
        with tempfile.TemporaryDirectory(prefix="uat-pi-wake-") as tmp:
            home = Path(tmp)
            _write_bin(home / "bin")
            base = home_env(home, {"PI_OFFLINE": "1", "PI_SKIP_VERSION_CHECK": "1"})
            env = {**base, "PATH": f"{home / 'bin'}:{base['PATH']}"}
            if not install("uat-pi-wake", TARGET, home, env):
                return 1
            write_stub_models(home / ".pi" / "agent", server.server_port)
            frame, lines = _run(env, home, ci)
        server.shutdown()
        frames.append(f"=== ci={ci} (wake expected: {wakes}) ===\n{frame}\n")
        woke = any("CI" in line for line in lines)
        if woke != wakes:
            failures.append(f"ci={ci}: wake entry {'missing' if wakes else 'present'}.")
    if FRAME_FILE:
        Path(FRAME_FILE).write_text("\n".join(frames), encoding="utf-8")
    for failure in failures:
        print(f"uat-pi-wake: {failure}", file=sys.stderr)
    if failures:
        print("\n".join(frames), file=sys.stderr)
        return 1
    print("uat-pi-wake: the wake note shows in chat. A quiet event shows none.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
