"""Shared pieces of the per-frontend UAT flows: a stub model server and an install.

A flow installs llm-prompts for its frontend into a temporary home, launches the real
frontend against ``stub_server`` and checks the request the frontend sent.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import subprocess
import sys
import threading
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path

REPLY = "UAT-OK"
INSTALL = "from llm_prompts.cli import main; raise SystemExit(main())"


def _openai_events(delta: dict[str, Any] | None = None) -> list[str]:
    chunk = {
        "id": "uat",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "uat",
    }
    delta = {"role": "assistant", **(delta or {"content": REPLY})}
    finish = "tool_calls" if "tool_calls" in delta else "stop"
    usage = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
    bodies = [
        {**chunk, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
        {
            **chunk,
            "choices": [{"index": 0, "delta": {}, "finish_reason": finish}],
            "usage": usage,
        },
    ]
    return [f"data: {json.dumps(body)}\n\n" for body in bodies] + ["data: [DONE]\n\n"]


def _anthropic_events() -> list[str]:
    message: dict[str, Any] = {
        "id": "uat",
        "type": "message",
        "role": "assistant",
        "model": "uat",
        "content": [],
        "stop_reason": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }
    events = [
        ("message_start", {"type": "message_start", "message": message}),
        (
            "content_block_start",
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            },
        ),
        (
            "content_block_delta",
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": REPLY},
            },
        ),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        (
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn"},
                "usage": {"output_tokens": 1},
            },
        ),
        ("message_stop", {"type": "message_stop"}),
    ]
    return [f"event: {name}\ndata: {json.dumps(body)}\n\n" for name, body in events]


def _responses_events() -> list[str]:
    message = {
        "type": "message",
        "role": "assistant",
        "id": "uat-message",
        "content": [{"type": "output_text", "text": REPLY}],
    }
    usage = {
        "input_tokens": 1,
        "input_tokens_details": None,
        "output_tokens": 1,
        "output_tokens_details": None,
        "total_tokens": 2,
    }
    bodies = (
        {"type": "response.created", "response": {"id": "uat"}},
        {"type": "response.output_item.done", "item": message},
        {"type": "response.completed", "response": {"id": "uat", "usage": usage}},
    )
    return [f"event: {b['type']}\ndata: {json.dumps(b)}\n\n" for b in bodies]


def stub_server(
    requests: list[dict[str, Any]],
    anthropic: bool = False,
    responses: bool = False,
    script: list[dict[str, Any]] | None = None,
) -> ThreadingHTTPServer:
    """Start a stub model server that answers each request with ``REPLY``.

    Args:
        requests: Each model request body is appended here.
        anthropic: True for the messages API.
        responses: True for the OpenAI responses API. With neither flag set, the
            server speaks chat completions.
        script: Chat completion deltas. Each request takes the next one, and
            ``REPLY`` is the answer once it is empty.

    Returns:
        The running server.
    """
    script = [] if script is None else script

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if not self.path.endswith("/count_tokens"):
                requests.append(body)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            if anthropic:
                events = _anthropic_events()
            elif responses:
                events = _responses_events()
            else:
                events = _openai_events(script.pop(0) if script else None)
            for event in events:
                self.wfile.write(event.encode())

        def log_message(self, *_: object) -> None:
            """Keep the stub quiet."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def install(flow: str, target: str, home: Path, env: dict[str, str]) -> bool:
    """Install llm-prompts for ``target`` into ``home``.

    Returns:
        True where the install worked, else False after printing the error.
    """
    installed = subprocess.run(
        [
            sys.executable,
            "-c",
            INSTALL,
            "install",
            target,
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
            f"{flow}: the {target} install failed.\n{installed.stderr}",
            file=sys.stderr,
        )
    return not installed.returncode


def skill_names(skills: Path) -> set[str]:
    """Names of the installed skills that the frontend lists for the model.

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


def home_env(home: Path, extra: dict[str, str]) -> dict[str, str]:
    """The environment of a frontend run in a temporary home.

    Returns:
        ``PATH``, the home and config dirs, then ``extra``.
    """
    return {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        **extra,
    }


def run_frontend(
    command: list[str], env: dict[str, str], home: Path
) -> subprocess.CompletedProcess[str]:
    """Run the frontend once, in ``home``, with no stdin.

    Returns:
        The finished process, with its output captured.
    """
    return subprocess.run(
        command,
        env=env,
        cwd=home,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def write_stub_models(agent: Path, port: int) -> None:
    """Point pi at the stub model server.

    Args:
        agent: The pi agent directory under the temporary home.
        port: The stub server port.
    """
    models = {
        "providers": {
            "uat": {
                "baseUrl": f"http://127.0.0.1:{port}/v1",
                "api": "openai-completions",
                "apiKey": "uat",
                "models": [{"id": "stub", "name": "stub"}],
            }
        }
    }
    (agent / "models.json").write_text(json.dumps(models), encoding="utf-8")
