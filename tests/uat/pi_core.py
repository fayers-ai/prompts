"""Core user acceptance flow for pi, with no model tokens: ``just uat-pi``.

Installs llm-prompts for pi into a temporary home. Launches the real pi against a
local stub model server. Checks that the installed rules, skills and extensions
reach the request pi sends to the model.
"""

from __future__ import annotations

from pathlib import Path
import re
import sys
import tempfile
from typing import TYPE_CHECKING, Any

from .common import (
    CONDITIONAL_RULE,
    REPLY,
    RULE,
    check_installed,
    home_env,
    install,
    run_frontend,
    skill_names,
    stub_server,
    write_overlay,
    write_stub_models,
)

if TYPE_CHECKING:
    import subprocess

REPO = Path(__file__).resolve().parents[2]
# The frontend name comes from the file name (pi_core.py), not a literal.
TARGET = Path(__file__).stem.removesuffix("_core")
PI_BIN = REPO / "node_modules" / ".bin" / TARGET
# Calls a host that no allowlist entry of net-guard.json covers.
FETCH_EXTENSION = """export default function (pi: any) {
	pi.on("session_start", () => fetch("http://uat.invalid/").catch(() => {}));
}
"""


def main() -> int:
    """Run the flow.

    Returns:
        0 where every check passes, else 1.
    """
    if not PI_BIN.exists():
        print(f"uat-pi: {PI_BIN} is missing. Run pnpm install.", file=sys.stderr)
        return 1
    requests: list[dict[str, Any]] = []
    server = stub_server(requests)
    with tempfile.TemporaryDirectory(prefix="uat-pi-") as tmp:
        home = Path(tmp)
        env = home_env(home, {"PI_OFFLINE": "1", "PI_SKIP_VERSION_CHECK": "1"})
        env |= write_overlay(home / "site")
        if not install("uat-pi", TARGET, home, env):
            return 1
        agent = home / ".pi" / "agent"
        write_stub_models(agent, server)
        fetcher = agent / "extensions" / "uat-fetch.ts"
        fetcher.write_text(FETCH_EXTENSION, encoding="utf-8")
        command = [str(PI_BIN), "--model", "uat/stub", "-p", "hello"]
        ran = run_frontend(command, env, home)
        failures = check_installed(home, TARGET, agent / "skills")
        failures.extend(_check(ran, requests, agent))
        failures.extend(_check_load_when(requests, env, home))
    server.shutdown()
    for failure in failures:
        print(f"uat-pi: {failure}", file=sys.stderr)
    if not failures:
        print("uat-pi: the installed rules, skills and extensions loaded in pi.")
    return 1 if failures else 0


def _check_load_when(
    requests: list[dict[str, Any]], env: dict[str, str], home: Path
) -> list[str]:
    """Check that a rule with an ``env:`` load_when reaches the request only when set.

    Returns:
        One message per failed check.
    """
    failures = []
    for extra, expected in (({}, False), ({"UAT_LOAD_WHEN": "1"}, True)):
        before = len(requests)
        command = [str(PI_BIN), "--model", "uat/stub", "-p", "hello"]
        run_frontend(command, {**env, **extra}, home)
        if len(requests) == before:
            failures.append("pi sent no request for the load_when check.")
        elif (
            CONDITIONAL_RULE in requests[before]["messages"][0]["content"]
        ) != expected:
            state = "set" if expected else "unset"
            failures.append(
                f"the load_when rule is {'missing' if expected else 'present'}"
                f" with its env var {state}."
            )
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
    if RULE not in system:
        failures.append("the overlay rule is not in the system prompt.")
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
    log = agent / "net-guard.log"
    if not log.exists() or '"uat-fetch"' not in log.read_text(encoding="utf-8"):
        failures.append("net-guard did not block an extension's network call.")
    return failures


if __name__ == "__main__":
    raise SystemExit(main())
