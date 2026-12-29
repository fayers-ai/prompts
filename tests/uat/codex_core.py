"""Core user acceptance flow for Codex, with no model tokens: ``just uat-codex``.

Installs llm-prompts for Codex into a temporary home. Launches the real Codex
against a local stub model server that speaks the Responses API. Checks that the
installed rules and skills reach the request Codex sends to the model.
"""

from __future__ import annotations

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
CODEX_BIN = REPO / "node_modules" / ".bin" / NAME


def main() -> int:
    """Run the flow.

    Returns:
        0 where every check passes, else 1.
    """
    if not CODEX_BIN.exists():
        print(f"uat-codex: {CODEX_BIN} is missing. Run pnpm install.", file=sys.stderr)
        return 1
    requests: list[dict[str, Any]] = []
    server = stub_server(requests, responses=True)
    with tempfile.TemporaryDirectory(prefix="uat-codex-") as tmp:
        home = Path(tmp)
        env = home_env(home, {"UAT_API_KEY": "uat"})
        env |= write_overlay(home / "site")
        if not install("uat-codex", NAME, home, env):
            return 1
        failures = check_installed(home, NAME, home / ".codex" / "skills")
        with (home / ".codex" / "config.toml").open("a", encoding="utf-8") as config:
            config.write(
                f'model = "stub"\nmodel_provider = "uat"\n\n[model_providers.uat]\n'
                f'name = "uat"\nbase_url = "http://127.0.0.1:{server.server_port}/v1"\n'
                f'wire_api = "responses"\nenv_key = "UAT_API_KEY"\n'
            )
        command = [str(CODEX_BIN), "exec", "--skip-git-repo-check", "hello"]
        ran = run_frontend(command, env, home)
        failures.extend(_check(ran, requests, home / ".codex"))
    server.shutdown()
    for failure in failures:
        print(f"uat-codex: {failure}", file=sys.stderr)
    if not failures:
        print("uat-codex: the installed rules and skills loaded in Codex.")
    return 1 if failures else 0


def _check(
    ran: subprocess.CompletedProcess[str],
    requests: list[dict[str, Any]],
    codex: Path,
) -> list[str]:
    """Compare the codex run and the request it sent with the installed files.

    Returns:
        One message per failed check.
    """
    failures = []
    if ran.returncode or REPLY not in ran.stdout:
        failures.append(
            f"codex did not print the stub reply (exit {ran.returncode})."
            f"\n{ran.stdout}{ran.stderr}"
        )
    if not requests:
        return [*failures, "codex sent no request to the stub model."]
    prompt = "\n".join(
        part["text"]
        for item in requests[0]["input"]
        for part in item.get("content") or []
        if isinstance(part, dict) and "text" in part
    )
    agents_md = (codex / "AGENTS.md").read_text(encoding="utf-8").strip()
    if agents_md not in prompt:
        failures.append("the installed AGENTS.md rules are not in the request.")
    if RULE not in prompt:
        failures.append("the overlay rule is not in the request.")
    listed = set(re.findall(r"^- ([^:\n]+): .*\(file: ", prompt, re.MULTILINE))
    failures.extend(
        f"the installed skill {name} is not listed."
        for name in sorted(skill_names(codex / "skills") - listed)
    )
    return failures


if __name__ == "__main__":
    raise SystemExit(main())
