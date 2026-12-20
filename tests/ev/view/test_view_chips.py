"""Tests for the per-state agent chips in the eagle-vision view."""

from __future__ import annotations

import http.client
import json
import shutil
import subprocess
import threading
from typing import TYPE_CHECKING

from conftest import load_skill_script
import pytest

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = [
    pytest.mark.skipif(shutil.which("node") is None, reason="node missing"),
    pytest.mark.real_io,
]


@pytest.fixture
def page(tmp_path: Path) -> str:
    """The page the view server serves at /."""
    focus = load_skill_script("eagle-vision", "focus.py")
    focus.cmd_init(tmp_path / "plan")
    server = focus.make_view_server(tmp_path / "plan", 0)
    threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    ).start()
    client = http.client.HTTPConnection("127.0.0.1", server.server_port)
    try:
        client.request("GET", "/")
        html: str = client.getresponse().read().decode()
    finally:
        client.close()
        server.shutdown()
        server.server_close()
    return html


def _run(page: str, case: str) -> object:
    """Run a case script after the page's chip-state block and parse its JSON output."""
    block = page.split("// chip-state:start", 1)[1].split("// chip-state:end", 1)[0]
    done = subprocess.run(
        [str(shutil.which("node")), "-e", block + case],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(done.stdout)


def test_running_chip_state_follows_last_tool_and_quiet_time(page: str) -> None:
    """Each running chip takes its state from the last tool and its update time."""
    case = """
const now = Date.now(), fresh = new Date(now - 1000).toISOString();
const run = (last, extra) =>
  chipState({ state: "running", updated: fresh, last, ...extra }, now);
console.log(JSON.stringify({
  edit: run("Edit: f"), pi_edit: run("edit: f"), read: run("Read: f"),
  grep: run("Grep: x"), bash: run("Bash: ls"), repl: run("REPL"),
  work: run("Agent: x"),
  old: run("Edit: f", { updated: new Date(now - 300000).toISOString() }),
  empty: run("Edit: f", { updated: "" }),
  done: chipState({ state: "done", updated: "", last: "" }, now),
  stopped: chipState({ state: "stopped", updated: "", last: "" }, now),
}));
"""
    assert _run(page, case) == {
        "edit": "edit",
        "pi_edit": "edit",
        "read": "read",
        "grep": "read",
        "bash": "exec",
        "repl": "exec",
        "work": "work",
        "old": "quiet",
        "empty": "quiet",
        "done": "done",
        "stopped": "stopped",
    }


def test_chip_delay_differs_by_name_and_keeps_phase(page: str) -> None:
    """Names get distinct phases and a later time shifts the phase by the gap."""
    case = """
const t = 1700000000000, ms = s => Number(s.slice(1, -2));
console.log(JSON.stringify({
  a: chipDelay("a", t), b: chipDelay("b", t),
  step: (ms(chipDelay("a", t + 500)) - ms(chipDelay("a", t)) + 60000) % 60000,
}));
"""
    out = _run(page, case)
    assert isinstance(out, dict)
    assert out["a"] != out["b"]
    assert out["step"] == 500
