"""Core user acceptance flow for OpenCode, with no model tokens: ``just uat-opencode``.

Installs llm-prompts for OpenCode into a temporary home. Launches the real OpenCode
against a local stub model server that speaks the OpenAI chat completions API.
Checks that the installed rules and skills reach the request OpenCode sends to the
model.
"""

# pylint: disable=duplicate-code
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

from .common import RULE, check_installed, write_overlay

REPLY = "UAT-OK"
REPO = Path(__file__).resolve().parents[2]
NAME = Path(__file__).stem.removesuffix("_core")
BIN = REPO / "node_modules" / ".bin" / NAME
INSTALL = "from llm_prompts.cli import main; raise SystemExit(main())"


def _stub_server(requests: list[dict[str, Any]]) -> ThreadingHTTPServer:
    """Start a stub model server that answers every request with ``REPLY``.

    Returns:
        The running server. Each request body is appended to ``requests``.
    """

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            requests.append(
                json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            chunk = {
                "id": "uat",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "uat",
            }
            delta = {"role": "assistant", "content": REPLY}
            usage = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
            for body in (
                {
                    **chunk,
                    "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
                },
                {
                    **chunk,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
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


def main() -> int:
    """Run the flow.

    Returns:
        0 where every check passes, else 1.
    """
    if not BIN.exists():
        print(f"uat-opencode: {BIN} is missing. Run pnpm install.", file=sys.stderr)
        return 1
    requests: list[dict[str, Any]] = []
    server = _stub_server(requests)
    with tempfile.TemporaryDirectory(prefix="uat-opencode-") as tmp:
        home = Path(tmp)
        env = {
            "PATH": os.environ["PATH"],
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_CACHE_HOME": str(home / ".cache"),
            "XDG_DATA_HOME": str(home / ".local" / "share"),
            **write_overlay(home / "site"),
        }
        installed = subprocess.run(
            [
                sys.executable,
                "-c",
                INSTALL,
                "install",
                NAME,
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
                f"uat-opencode: the opencode install failed.\n{installed.stderr}",
                file=sys.stderr,
            )
            return 1
        config = home / ".config" / NAME
        settings = {
            "autoupdate": False,
            "share": "disabled",
            "provider": {
                "uat": {
                    "npm": "@ai-sdk/openai-compatible",
                    "name": "uat",
                    "options": {
                        "baseURL": f"http://127.0.0.1:{server.server_port}/v1",
                        "apiKey": "uat",
                    },
                    "models": {"stub": {"name": "stub"}},
                }
            },
        }
        (config / "opencode.json").write_text(json.dumps(settings), encoding="utf-8")
        ran = subprocess.run(
            [str(BIN), "run", "-m", "uat/stub", "hello"],
            env=env,
            cwd=home,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        failures = check_installed(home, NAME, config / "skills")
        failures.extend(_check(ran, requests, config))
    server.shutdown()
    for failure in failures:
        print(f"uat-opencode: {failure}", file=sys.stderr)
    if not failures:
        print("uat-opencode: the installed rules and skills loaded in OpenCode.")
    return 1 if failures else 0


def _check(
    ran: subprocess.CompletedProcess[str],
    requests: list[dict[str, Any]],
    config: Path,
) -> list[str]:
    """Compare the OpenCode run and the request it sent with the installed files.

    Returns:
        One message per failed check.
    """
    failures = []
    if ran.returncode or REPLY not in ran.stdout:
        failures.append(
            f"opencode did not print the stub reply (exit {ran.returncode})."
            f"\n{ran.stdout}{ran.stderr}"
        )
    # OpenCode also sends a title request, which offers no tools.
    request = next((r for r in requests if r.get("tools")), None)
    if request is None:
        return [*failures, "opencode sent no agent request with tools."]
    system = "\n".join(
        str(m["content"]) for m in request["messages"] if m["role"] == "system"
    )
    agents_md = (config / "AGENTS.md").read_text(encoding="utf-8").strip()
    if agents_md not in system:
        failures.append("the installed AGENTS.md rules are not in the system prompt.")
    if RULE not in system:
        failures.append("the overlay rule is not in the system prompt.")
    listed = set(re.findall(r"<name>([^<]+)</name>", system))
    installed = {p.parent.name for p in (config / "skills").glob("*/SKILL.md")}
    failures.extend(
        f"the installed skill {name} is not listed."
        for name in sorted(installed - listed)
    )
    return failures


if __name__ == "__main__":
    raise SystemExit(main())
