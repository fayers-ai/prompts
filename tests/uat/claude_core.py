"""Core user acceptance flow for Claude Code, with no model tokens: ``just uat-claude``.

Installs llm-prompts for Claude Code into a temporary home. Launches the real Claude
Code against a local stub model server that speaks the Anthropic messages API. Checks
that the installed rules and skills reach the request Claude Code sends to the model.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import tempfile
from typing import TYPE_CHECKING, Any

from .common import (
    REPLY,
    RULE,
    check_installed,
    home_env,
    install,
    run_frontend,
    skill_names,
    stub_server,
    write_overlay,
)

if TYPE_CHECKING:
    import subprocess

REPO = Path(__file__).resolve().parents[2]
NAME = Path(__file__).stem.removesuffix("_core")
TARGET = f"{NAME}-code"
CLAUDE_BIN = REPO / "node_modules" / ".bin" / NAME


def main() -> int:
    """Run the flow.

    Returns:
        0 where every check passes, else 1.
    """
    if not CLAUDE_BIN.exists():
        print(
            f"uat-claude: {CLAUDE_BIN} is missing. Run pnpm install.", file=sys.stderr
        )
        return 1
    requests: list[dict[str, Any]] = []
    server = stub_server(requests, anthropic=True)
    with tempfile.TemporaryDirectory(prefix="uat-claude-") as tmp:
        home = Path(tmp)
        env = home_env(
            home,
            {
                "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{server.server_port}",
                "ANTHROPIC_API_KEY": "uat",
                "DISABLE_AUTOUPDATER": "1",
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            },
        )
        env |= write_overlay(home / "site")
        if not install("uat-claude", TARGET, home, env):
            return 1
        command = [str(CLAUDE_BIN), "--model", "uat", "-p", "hello"]
        ran = run_frontend(command, env, home)
        failures = check_installed(home, TARGET, home / ".claude" / "skills")
        failures.extend(_check(ran, requests, home / ".claude"))
    server.shutdown()
    for failure in failures:
        print(f"uat-claude: {failure}", file=sys.stderr)
    if not failures:
        print("uat-claude: the installed rules and skills loaded in Claude Code.")
    return 1 if failures else 0


def _check(
    ran: subprocess.CompletedProcess[str], requests: list[dict[str, Any]], claude: Path
) -> list[str]:
    """Compare the Claude Code run and the request it sent with the installed files.

    Returns:
        One message per failed check.
    """
    failures = []
    if ran.returncode or REPLY not in ran.stdout:
        failures.append(
            f"Claude Code did not print the stub reply (exit {ran.returncode})."
            f"\n{ran.stdout}{ran.stderr}"
        )
    if not requests:
        return [*failures, "Claude Code sent no request to the stub model."]
    request = json.dumps(requests[0])
    if RULE not in request:
        failures.append("the overlay rule is not in the request.")
    failures.extend(
        f"the installed rule {rule.name} is not in the request."
        for rule in sorted((claude / "rules").glob("*.md"))
        if not _is_conditional(rule) and _first_line(rule) not in request
    )
    failures.extend(
        f"the installed skill {name} is not listed."
        for name in sorted(skill_names(claude / "skills"))
        if name not in request
    )
    return failures


def _is_conditional(rule: Path) -> bool:
    """Whether Claude Code loads the rule only when it touches a matching file.

    Returns:
        True where the rule's frontmatter has a ``paths`` key.
    """
    text = rule.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return False
    return re.search(r"^paths:", text.split("---")[1], re.MULTILINE) is not None


def _first_line(rule: Path) -> str:
    """The first body line of a rule file, as JSON text.

    Returns:
        The line, escaped as it appears inside the JSON request. Empty for no body.
    """
    text = rule.read_text(encoding="utf-8")
    body = text.split("---", 2)[-1] if text.startswith("---") else text
    line = next((line for line in body.splitlines() if line.strip()), "")
    return json.dumps(line.strip())[1:-1]


if __name__ == "__main__":
    raise SystemExit(main())
