"""Core user acceptance flow for pi, with no model tokens: ``just uat-pi``.

Installs llm-prompts for pi into a temporary home. Launches the real pi against a
local stub model server. Checks that the installed rules, skills and extensions
reach the request pi sends to the model.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
from typing import TYPE_CHECKING, Any

from .common import (
    REPLY,
    home_env,
    install,
    run_frontend,
    skill_names,
    stub_server,
)

if TYPE_CHECKING:
    from collections.abc import Callable

# Tools that the installed llm-prompts extensions register.
EXTENSION_TOOLS = ("checkpoint", "compact_now", "consult", "fork", "transcript", "work")
BIG_RESULT = 50000
# A tool the llm-prompts extension's hide-tools feature hides with no UI.
HEADLESS_HIDDEN_TOOL = "asks"
REPO = Path(__file__).resolve().parents[2]
# The frontend name comes from the file name (pi_core.py), not a literal.
TARGET = Path(__file__).stem.removesuffix("_core")
PI_BIN = REPO / "node_modules" / ".bin" / TARGET


TODOS_STUB = (
    'On a side request, a "btw" message, an idea you raised, a gap in delivered work '
    "or a list being worked through"
)


def main() -> int:
    """Run the flow.

    Returns:
        0 where every check passes, else 1.
    """
    if not PI_BIN.exists():
        print(f"uat-pi: {PI_BIN} is missing. Run pnpm install.", file=sys.stderr)
        return 1
    requests: list[dict[str, Any]] = []
    script: list[dict[str, Any]] = []
    server = stub_server(requests, script=script)
    with tempfile.TemporaryDirectory(prefix="uat-pi-") as tmp:
        home = Path(tmp)
        env = home_env(home, {"PI_OFFLINE": "1", "PI_SKIP_VERSION_CHECK": "1"})
        if not install("uat-pi", TARGET, home, env):
            return 1
        agent = home / ".pi" / "agent"
        models = {
            "providers": {
                "uat": {
                    "baseUrl": f"http://127.0.0.1:{server.server_port}/v1",
                    "api": "openai-completions",
                    "apiKey": "uat",
                    "models": [{"id": "stub", "name": "stub"}],
                }
            }
        }
        (agent / "models.json").write_text(json.dumps(models), encoding="utf-8")
        command = [str(PI_BIN), "--model", "uat/stub", "-p", "hello"]
        ran = run_frontend(command, env, home)
        failures = _check(ran, requests, agent)
        failures.extend(_check_result_cap(env, home, requests, script))
        failures.extend(_check_load_when(requests, agent, env, home))
        failures.extend(_check_change_dir(requests, script, env, home))
    server.shutdown()
    for failure in failures:
        print(f"uat-pi: {failure}", file=sys.stderr)
    if not failures:
        print("uat-pi: the installed rules, skills and extensions loaded in pi.")
    return 1 if failures else 0


def _check_load_when(
    requests: list[dict[str, Any]], agent: Path, env: dict[str, str], home: Path
) -> list[str]:
    """Check that a rule with an ``env:`` load_when reaches the request only when set.

    Returns:
        One message per failed check.
    """
    marker = "UAT-LOAD-WHEN-MARKER"
    (agent / "rules" / "uat-load-when.md").write_text(marker, encoding="utf-8")
    conditional = agent / "conditional-rules.json"
    rules = json.loads(conditional.read_text(encoding="utf-8"))
    rules["env:UAT_LOAD_WHEN"] = ["uat-load-when.md"]
    conditional.write_text(json.dumps(rules), encoding="utf-8")
    failures = []
    for extra, expected in (({}, False), ({"UAT_LOAD_WHEN": "1"}, True)):
        before = len(requests)
        subprocess.run(
            [str(PI_BIN), "--model", "uat/stub", "-p", "hello"],
            env={**env, **extra},
            cwd=home,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        if len(requests) == before:
            failures.append("pi sent no request for the load_when check.")
        elif (marker in requests[before]["messages"][0]["content"]) != expected:
            state = "set" if expected else "unset"
            failures.append(
                f"the load_when rule is {'missing' if expected else 'present'}"
                f" with its env var {state}."
            )
    return failures


# Adds a context file once the marker file exists, as a prior system patch.
PATCH_EXTENSION = """import fs from "node:fs";
import path from "node:path";
export default function (pi: any) {
	pi.on("before_agent_start", ({ systemPromptOptions }: any) => {
		if (fs.existsSync(path.join(process.env.HOME!, "patch-on"))) {
			systemPromptOptions.contextFiles.push({
				path: "/uat/patch.md",
				content: "UAT-PATCH-MARKER",
			});
		}
	});
}
"""


class _Rpc:
    """A pi rpc session that reports when pi settles and what failed."""

    def __init__(self, command: list[str], env: dict[str, str], cwd: Path) -> None:
        self.settled = 0
        self.idle = True
        self.errors: list[str] = []
        self.pi = subprocess.Popen(
            command,
            env=env,
            cwd=cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in self.pi.stdout:  # type: ignore[union-attr]
            try:
                event = json.loads(line)
            except ValueError:
                continue
            kind = event.get("type")
            if kind == "agent_start":
                self.idle = False
            elif kind == "agent_settled":
                self.settled += 1
                self.idle = True
            elif kind == "response" and event.get("success") is False:
                self.errors.append(f"rpc {event.get('command')}: {event.get('error')}")

    def prompt(self, text: str, reached: Callable[[], bool], settles: int) -> bool:
        """Send a prompt and wait for the requests and for pi to settle.

        Returns:
            True once pi has settled with the requests sent.
            False on an error or timeout.
        """
        before = self.settled
        self.idle = False
        line = json.dumps({"type": "prompt", "message": text}) + "\n"
        self.pi.stdin.write(line)  # type: ignore[union-attr]
        self.pi.stdin.flush()  # type: ignore[union-attr]
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            if self.errors or self.pi.poll() is not None:
                return False
            if reached() and self.idle and self.settled >= before + settles:
                return True
            time.sleep(0.1)
        return False


def _check_change_dir(
    requests: list[dict[str, Any]],
    script: list[dict[str, Any]],
    env: dict[str, str],
    home: Path,
) -> list[str]:
    """Check that a change_dir switch keeps the earlier request prefix.

    A system patch is added before the switch. The request after the switch must
    start with the messages and tools of the request before it, and the new
    directory's AGENTS.md must arrive in a message after them.

    Returns:
        One message per failed check.
    """
    old, new = home / "cd-old", home / "cd-new"
    old.mkdir()
    new.mkdir()
    marker = "UAT-NEW-DIR-MARKER"
    (new / "AGENTS.md").write_text(marker, encoding="utf-8")
    extension = home / "cd-patch.ts"
    extension.write_text(PATCH_EXTENSION, encoding="utf-8")
    call = {
        "index": 0,
        "id": "call_cd",
        "type": "function",
        "function": {"name": "change_dir", "arguments": json.dumps({"path": str(new)})},
    }
    script.extend([{}, {"tool_calls": [call]}])
    first = len(requests)
    command = [str(PI_BIN), "--mode", "rpc", "--model", "uat/stub"]
    command += ["-e", str(extension)]
    rpc = _Rpc(command, env, old)
    try:
        time.sleep(3)
        settled = rpc.prompt("hello", lambda: len(requests) >= first + 1, 1)
        if settled:
            (home / "patch-on").write_text("1", encoding="utf-8")
            settled = rpc.prompt("go", lambda: len(requests) >= first + 4, 2)
    finally:
        rpc.pi.terminate()
    if rpc.errors:
        return [f"the change_dir flow failed: {error}" for error in rpc.errors]
    if not settled:
        return ["pi did not settle in the change_dir flow."]
    sent = requests[first:]
    if len(sent) < 4:
        return [f"the change_dir flow sent {len(sent)} requests, not 4."]
    before, after = sent[2], sent[3]
    failures = []
    if after["messages"][: len(before["messages"])] != before["messages"]:
        failures.append("the request after change_dir changed the earlier messages.")
    if after["tools"] != before["tools"]:
        failures.append("change_dir changed the tool list.")
    appended = json.dumps(after["messages"][len(before["messages"]) :])
    if marker not in appended or marker in json.dumps(after["messages"][0]):
        failures.append("the new directory AGENTS.md is not in a later message.")
    return failures


def _check(
    ran: subprocess.CompletedProcess[str], requests: list[dict[str, Any]], agent: Path
) -> list[str]:
    """Compare the pi run and the request it sent with the installed files.

    Returns:
        One message per failed check.
    """
    failures = []
    if ran.returncode or REPLY not in ran.stdout:
        failures.append(
            f"pi did not print the stub reply (exit {ran.returncode})."
            f"\n{ran.stdout}{ran.stderr}"
        )
    if not requests:
        return [*failures, "pi sent no request to the stub model."]
    request = requests[0]
    system = request["messages"][0]["content"]
    agents_md = (agent / "AGENTS.md").read_text(encoding="utf-8").strip()
    if agents_md not in system:
        failures.append("the installed AGENTS.md rules are not in the system prompt.")
    if TODOS_STUB not in system:
        failures.append("the TODOs rule stub is not in the system prompt.")
    listed = set(re.findall(r"<skill>\s*<name>([^<]+)</name>", system))
    failures.extend(
        f"the installed skill {name} is not listed."
        for name in sorted(skill_names(agent / "skills") - listed)
    )
    failures.extend(
        f"the skill {name} is listed, but disables model invocation."
        for name in sorted(
            {p.parent.name for p in (agent / "skills").glob("*/SKILL.md")}
            & (listed - skill_names(agent / "skills"))
        )
    )
    tools = {tool["function"]["name"] for tool in request["tools"]}
    failures.extend(
        f"the extension tool {name} is not offered."
        for name in EXTENSION_TOOLS
        if name not in tools
    )
    if HEADLESS_HIDDEN_TOOL in tools:
        failures.append(
            f"the extension tool {HEADLESS_HIDDEN_TOOL} is offered with no UI."
        )
    return failures


def _check_result_cap(
    env: dict[str, str],
    home: Path,
    requests: list[dict[str, Any]],
    script: list[dict[str, Any]],
) -> list[str]:
    """Check that pi caps an oversized tool result before the model sees it.

    The stub asks for a bash call that prints far more than the cap, then replies.

    Returns:
        One message per failed check.
    """
    command = f"python3 -c \"print('x' * {BIG_RESULT})\""
    call = {
        "index": 0,
        "id": "call_uat",
        "type": "function",
        "function": {"name": "bash", "arguments": json.dumps({"command": command})},
    }
    script.append({"tool_calls": [call]})
    seen = len(requests)
    ran = run_frontend([str(PI_BIN), "--model", "uat/stub", "-p", "run it"], env, home)
    script.clear()
    if len(requests) < seen + 2:
        return [f"result-cap: pi did not return the tool result.\n{ran.stderr}"]
    results = [m for m in requests[seen + 1]["messages"] if m["role"] == "tool"]
    text = json.dumps(results)
    if "[capped:" not in text or str(BIG_RESULT // 2 * "x") in text:
        return ["result-cap: the oversized tool result was not capped."]
    return []


if __name__ == "__main__":
    raise SystemExit(main())
