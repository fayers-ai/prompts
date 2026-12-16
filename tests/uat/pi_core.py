"""Core user acceptance flow for pi, with no model tokens: ``just uat-pi``.

Installs llm-prompts for pi into a temporary home. Launches the real pi against a
local stub model server. Checks that the installed rules, skills and extensions
reach the request pi sends to the model.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
from typing import Any

REPLY = "UAT-OK"
EXPERT_REPLY = "UAT-EXPERT-ANSWER"
# Tool calls the stub model makes in turn, one per tool result already in the request.
TOOL_SCRIPT = (
    (
        "consult",
        {"question": "Is the UAT stub reachable?", "evidence": ["UAT-EVIDENCE"]},
    ),
    ("transcript", {"pattern": EXPERT_REPLY}),
)
# Tools that the installed llm-prompts extensions register.
EXTENSION_TOOLS = ("checkpoint", "compact_now", "consult", "fork", "transcript", "work")
REPO = Path(__file__).resolve().parents[2]
# The frontend name comes from the file name (pi_core.py), not a literal.
TARGET = Path(__file__).stem.removesuffix("_core")
PI_BIN = REPO / "node_modules" / ".bin" / TARGET
INSTALL = "from llm_prompts.cli import main; raise SystemExit(main())"


def _stub_server(requests: list[dict[str, Any]]) -> ThreadingHTTPServer:
    """Start a stub model server.

    A request with tools makes the next scripted tool call from ``TOOL_SCRIPT``,
    then answers ``REPLY``. A request without tools gets ``EXPERT_REPLY``.

    Returns:
        The running server. Each request body is appended to ``requests``.
    """

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(request)
            step = sum(m["role"] == "tool" for m in request["messages"])
            call = None
            if request.get("tools") and step < len(TOOL_SCRIPT):
                name, arguments = TOOL_SCRIPT[step]
                call = [
                    {
                        "index": 0,
                        "id": f"uat-call-{step}",
                        "type": "function",
                        "function": {"name": name, "arguments": json.dumps(arguments)},
                    }
                ]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            chunk = {
                "id": "uat",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "uat",
            }
            text = REPLY if request.get("tools") else EXPERT_REPLY
            delta: dict[str, Any] = {"role": "assistant", "content": text}
            if call:
                delta = {"role": "assistant", "tool_calls": call}
            finish = "tool_calls" if call else "stop"
            usage = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
            for body in (
                {
                    **chunk,
                    "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
                },
                {
                    **chunk,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": finish}],
                    "usage": usage,
                },
            ):
                self.wfile.write(f"data: {json.dumps(body)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")

        def log_message(self, *_: object) -> None:
            """Keep the stub quiet."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _skill_names(skills: Path) -> set[str]:
    """Names of the installed skills that pi lists for the model.

    Returns:
        Each skill name, except those with ``disable-model-invocation`` set.
    """
    names = set()
    for skill in skills.glob("*/SKILL.md"):
        front = skill.read_text(encoding="utf-8").split("---")[1]
        if re.search(r"^disable-model-invocation:\s*true\s*$", front, re.MULTILINE):
            continue
        names.add(skill.parent.name)
    return names


def main() -> int:
    """Run the flow.

    Returns:
        0 where every check passes, else 1.
    """
    if not PI_BIN.exists():
        print(f"uat-pi: {PI_BIN} is missing. Run pnpm install.", file=sys.stderr)
        return 1
    requests: list[dict[str, Any]] = []
    server = _stub_server(requests)
    with tempfile.TemporaryDirectory(prefix="uat-pi-") as tmp:
        home = Path(tmp)
        env = {
            "PATH": os.environ["PATH"],
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_CACHE_HOME": str(home / ".cache"),
            "PI_OFFLINE": "1",
            "PI_SKIP_VERSION_CHECK": "1",
        }
        installed = subprocess.run(
            [
                sys.executable,
                "-c",
                INSTALL,
                "install",
                TARGET,
                "--no-update",
                "--root",
                str(home),
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if installed.returncode:
            print(
                f"uat-pi: the pi install failed.\n{installed.stderr}", file=sys.stderr
            )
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
        ran = subprocess.run(
            [str(PI_BIN), "--model", "uat/stub", "-p", "hello"],
            env=env,
            cwd=home,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        failures = _check(ran, requests, agent)
    server.shutdown()
    for failure in failures:
        print(f"uat-pi: {failure}", file=sys.stderr)
    if not failures:
        print("uat-pi: the installed rules, skills and extensions loaded in pi.")
    return 1 if failures else 0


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
    listed = set(re.findall(r"<skill>\s*<name>([^<]+)</name>", system))
    failures.extend(
        f"the installed skill {name} is not listed."
        for name in sorted(_skill_names(agent / "skills") - listed)
    )
    tools = {tool["function"]["name"] for tool in request["tools"]}
    failures.extend(
        f"the extension tool {name} is not offered."
        for name in EXTENSION_TOOLS
        if name not in tools
    )
    results = [
        str(m["content"]) for m in requests[-1]["messages"] if m["role"] == "tool"
    ]
    results += [""] * len(TOOL_SCRIPT)
    if EXPERT_REPLY not in results[0]:
        failures.append("the consult tool result did not reach the model.")
    if EXPERT_REPLY not in results[1]:
        failures.append("the transcript tool result did not reach the model.")
    return failures


if __name__ == "__main__":
    raise SystemExit(main())
