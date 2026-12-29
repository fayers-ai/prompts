"""Core user acceptance flow for Antigravity, with no model tokens.

Run it with ``just uat-antigravity``.

Installs llm-prompts for Antigravity into a temporary home. Launches the real
Antigravity CLI against a local stub Gemini server. Checks that the installed
rules and skills reach the request the CLI sends to the model.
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

from .common import RULE, check_installed, write_overlay

REPLY = "UAT-OK"
RULES_PREFIX = 2000
INSTALLER_URL = "https://antigravity.google/cli/install.sh"
# The frontend name comes from the file name (antigravity_core.py), not a literal.
TARGET = Path(__file__).stem.removesuffix("_core")
INSTALL = "from llm_prompts.cli import main; raise SystemExit(main())"


def _stub_server(requests: list[dict[str, Any]]) -> ThreadingHTTPServer:
    """Start a stub Gemini server that answers every request with ``REPLY``.

    Returns:
        The running server. Each request body is appended to ``requests``.
    """

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers["Content-Length"])
            requests.append(json.loads(self.rfile.read(length)))
            reply = {
                "candidates": [
                    {
                        "content": {"role": "model", "parts": [{"text": REPLY}]},
                        "finishReason": "STOP",
                        "index": 0,
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 1,
                    "candidatesTokenCount": 1,
                    "totalTokenCount": 2,
                },
                "modelVersion": "uat",
            }
            if "alt=sse" in self.path:
                payload = f"data: {json.dumps(reply)}\r\n\r\n".encode()
                content_type = "text/event-stream"
            else:
                payload = json.dumps(reply).encode()
                content_type = "application/json"
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_: object) -> None:
            """Keep the stub quiet."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _skill_names(skills: Path) -> set[str]:
    """Names of the installed skills that the model can invoke.

    Returns:
        Each skill name, except those with ``disable-model-invocation`` set.
    """
    hidden = re.compile(r"^disable-model-invocation:\s*true", re.MULTILINE)
    return {
        path.parent.name
        for path in skills.glob("*/SKILL.md")
        if not hidden.search(path.read_text(encoding="utf-8").split("---")[1])
    }


def _run(
    command: list[str], env: dict[str, str], **kwargs: Any
) -> subprocess.CompletedProcess[str]:
    """Run a command with no stdin and captured output.

    Returns:
        The finished process.
    """
    return subprocess.run(
        command,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        stdin=subprocess.DEVNULL,
        **kwargs,
    )


def main() -> int:
    """Run the flow.

    Returns:
        0 where every check passes, else 1.
    """
    requests: list[dict[str, Any]] = []
    server = _stub_server(requests)
    with tempfile.TemporaryDirectory(prefix="uat-antigravity-") as tmp:
        home = Path(tmp)
        env = {
            "PATH": os.environ["PATH"],
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_CACHE_HOME": str(home / ".cache"),
            "GEMINI_API_KEY": "uat",
            "GOOGLE_GEMINI_BASE_URL": f"http://127.0.0.1:{server.server_port}",
            **write_overlay(home / "site"),
        }
        command = [sys.executable, "-c", INSTALL, "install", TARGET, "--no-update"]
        installed = _run([*command, "--root", str(home)], env)
        if installed.returncode:
            print(
                f"uat-antigravity: the install failed.\n{installed.stderr}",
                file=sys.stderr,
            )
            return 1
        script = home / "install-agy.sh"
        fetched = _run(["curl", "-fsSL", "-o", str(script), INSTALLER_URL], env)
        if fetched.returncode:
            print(
                f"uat-antigravity: the CLI download failed.\n{fetched.stderr}",
                file=sys.stderr,
            )
            return 1
        agy_dir = home / ".local" / "bin"
        cli = _run(["bash", str(script), "--dir", str(agy_dir)], env, timeout=300)
        agy = agy_dir / "agy"
        if cli.returncode or not agy.exists():
            print(
                f"uat-antigravity: the CLI install failed.\n{cli.stdout}{cli.stderr}",
                file=sys.stderr,
            )
            return 1
        settings = home / ".gemini" / "antigravity-cli" / "settings.json"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps({"modelProvider": "gemini"}), encoding="utf-8")
        ran = _run([str(agy), "-p", "hello"], env, cwd=home, timeout=300)
        config = home / ".gemini" / "config"
        failures = check_installed(home, TARGET, config / "skills")
        failures.extend(_check(ran, requests, config))
    server.shutdown()
    for failure in failures:
        print(f"uat-antigravity: {failure}", file=sys.stderr)
    if not failures:
        print("uat-antigravity: the installed rules and skills loaded in Antigravity.")
    return 1 if failures else 0


def _check(
    ran: subprocess.CompletedProcess[str], requests: list[dict[str, Any]], config: Path
) -> list[str]:
    """Compare the Antigravity run and the request it sent with the installed files.

    Returns:
        One message per failed check.
    """
    failures = []
    if ran.returncode or REPLY not in ran.stdout:
        failures.append(
            f"Antigravity did not print the stub reply (exit {ran.returncode})."
            f"\n{ran.stdout}{ran.stderr}"
        )
    if not requests:
        return [*failures, "Antigravity sent no request to the stub model."]
    system = requests[0]["systemInstruction"]["parts"][0]["text"]
    agents_md = (config / "AGENTS.md").read_text(encoding="utf-8").strip()
    # Antigravity truncates long rules, so only the start must arrive.
    if agents_md[:RULES_PREFIX] not in system:
        failures.append("the installed AGENTS.md rules are not in the system prompt.")
    if RULE not in system:
        failures.append("the overlay rule is not in the system prompt.")
    listed = set(re.findall(r"^- ([\w.-]+) \(", system, re.MULTILINE))
    failures.extend(
        f"the installed skill {name} is not listed."
        for name in sorted(_skill_names(config / "skills") - listed)
    )
    return failures


if __name__ == "__main__":
    raise SystemExit(main())
