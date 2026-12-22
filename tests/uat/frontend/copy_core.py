"""Core acceptance flow for a new frontend, with no model tokens: ``just uat-frontend``.

Registers a copy of pi under a name no core frontend uses. Installs llm-prompts for the
copy and for pi into two temporary homes. Launches the real pi with the copy's home
against a local stub model server. Checks that the copy got the shared rules and skills
with no prompt source that names it.
"""

from __future__ import annotations

from pathlib import Path
import re
import sys
import tempfile
from typing import TYPE_CHECKING, Any

from fai_core import ToolRole
from fai_core.definitions.ai.frontends.pi import Pi

from llm_prompts import frontends
from llm_prompts.install import _conditions  # ruff: ignore[import-private-name]
from llm_prompts.install.when.conditions import any_members, resolve
from llm_prompts.render.template import parse_frontmatter

from ..common import (
    REPLY,
    home_env,
    install,
    run_frontend,
    skill_names,
    stub_server,
    write_stub_models,
)

if TYPE_CHECKING:
    from fai_core import Frontend

REPO = Path(__file__).resolve().parents[3]
PROMPTS = REPO / "src" / "llm_prompts" / "prompts"
PI_BIN = REPO / "node_modules" / ".bin" / Pi.name
NAME = "acme"


def main() -> int:
    """Run the flow.

    Returns:
        0 where every check passes, else 1.
    """
    if not PI_BIN.exists():
        print(f"uat-frontend: {PI_BIN} is missing. Run pnpm install.", file=sys.stderr)
        return 1
    failures = _check_sources()
    requests: list[dict[str, Any]] = []
    server = stub_server(requests)
    extra = {
        frontends.TEST_FRONTENDS_ENV: frontends.add_copy_spec("", NAME, Pi.name, {}),
        "PI_OFFLINE": "1",
        "PI_SKIP_VERSION_CHECK": "1",
    }
    with tempfile.TemporaryDirectory(prefix="uat-frontend-") as tmp:
        homes = {}
        for target in (NAME, Pi.name):
            home = homes[target] = Path(tmp) / target
            home.mkdir()
            if not install("uat-frontend", target, home, home_env(home, extra)):
                return 1
        home = homes[NAME]
        agent = home / Pi.base_path
        failures += _check_files(home, homes[Pi.name])
        write_stub_models(agent, server)
        command = [str(PI_BIN), "--model", "uat/stub", "-p", "hello"]
        ran = run_frontend(command, home_env(home, extra), home)
        if ran.returncode or REPLY not in ran.stdout:
            failures.append(
                f"pi did not print the stub reply (exit {ran.returncode})."
                f"\n{ran.stdout}{ran.stderr}"
            )
        if requests:
            system = requests[0]["messages"][0]["content"]
            failures += _check_request(system, agent, homes[Pi.name] / Pi.base_path)
        else:
            failures.append("pi sent no request to the stub model.")
    server.shutdown()
    for failure in failures:
        print(f"uat-frontend: {failure}", file=sys.stderr)
    if not failures:
        print("uat-frontend: the new frontend's rules and skills loaded in pi.")
    return 1 if failures else 0


def _check_sources() -> list[str]:
    """Check that no prompt source knows the copy.

    Returns:
        One message per failed check.
    """
    failures = [
        f"the prompt source {path.relative_to(PROMPTS)} names {NAME}."
        for path in sorted(PROMPTS.rglob("*"))
        if path.is_file() and NAME.encode() in path.read_bytes()
    ]
    if (PROMPTS / NAME).exists():
        failures.append(f"prompts/{NAME}/ exists.")
    return failures


def _shared(kind: str) -> set[str]:
    return {path.name for path in (PROMPTS / "shared" / kind).iterdir()}


def _needs_pi_sources(condition: str) -> bool:
    """Report whether pi can meet a condition only through its own prompt sources.

    Returns:
        True for a tool role pi has no native tool for, and for cross-author delegates.
    """
    return any(
        member == "has:cross-author-delegates"
        or (kind == "tool-role" and Pi.tool_name(ToolRole(value)) is None)
        for member in any_members(condition) or [condition]
        for kind, _, value in [member.partition(":")]
    )


def _pi_only() -> set[str]:
    """Name the shared rules and skills that the copy is not expected to get.

    Returns:
        Each rule file or skill folder with a ``load_when`` that pi meets through its
        own prompt sources and the copy does not meet.
    """
    copy: type[Frontend] = frontends.copy_frontend(Pi, NAME, {})
    shared = PROMPTS / "shared"
    sources = {path.name: path for path in (shared / "rules").iterdir()}
    sources |= {path.name: path / "SKILL.md" for path in (shared / "skills").iterdir()}
    return {
        name
        for name, path in sources.items()
        for item in _conditions(
            parse_frontmatter(path.read_text(encoding="utf-8"))[1].get("load_when", [])
        )
        if _needs_pi_sources(item)
        and resolve([item], Pi)[0]
        and not resolve([item], copy)[0]
    }


def _shared_files(home: Path) -> set[Path]:
    """List the installed shared rule and skill files.

    Returns:
        Each file's path relative to ``home``.
    """
    agent = home / Pi.base_path
    found = [agent / "rules" / name for name in _shared("rules")]
    for name in _shared("skills"):
        found.extend((agent / "skills" / name).rglob("*"))
    return {path.relative_to(home) for path in found if path.is_file()}


def _check_files(home: Path, pi_home: Path) -> list[str]:
    """Compare the copy's shared files with pi's, and look for unrendered Jinja.

    Returns:
        One message per failed check.
    """
    pi_only = _pi_only()
    base = Path(Pi.base_path)
    expected = {
        path
        for path in _shared_files(pi_home)
        if path.relative_to(base).parts[1] not in pi_only
    }
    failures = [
        f"the pi install holds no shared {kind}."
        for kind in ("rules", "skills")
        if not any(kind in path.parts for path in expected)
    ]
    installed = _shared_files(home)
    failures.extend(
        f"the copy's install is missing {path}."
        for path in sorted(expected - installed)
    )
    for path in sorted(installed):
        if path.suffix != ".md":
            continue
        text = (home / path).read_text(encoding="utf-8")
        if "{{" in text or "{%" in text:
            failures.append(f"{path} holds unrendered Jinja.")
    return failures


def _words(text: str) -> str:
    """Drop the frontmatter and the whitespace differences of a rule.

    Returns:
        The words of the body, separated by single spaces.
    """
    if text.startswith("---\n"):
        text = text.split("---\n", 2)[2]
    return " ".join(text.split())


def _check_request(system: str, agent: Path, pi_agent: Path) -> list[str]:
    """Check that the copy's shared rules and skills reach the model request.

    A shared rule is expected where pi's own global ``AGENTS.md`` holds it, as the
    other rules load only on a path, a condition or a delegate role.

    Returns:
        One message per failed check.
    """
    pi_global = _words((pi_agent / "AGENTS.md").read_text(encoding="utf-8"))
    rules = [
        name
        for name in sorted(_shared("rules") - _pi_only())
        if (pi_agent / "rules" / name).is_file()
        and _words((pi_agent / "rules" / name).read_text(encoding="utf-8")) in pi_global
    ]
    sent = _words(system)
    failures = [] if rules else ["no shared rule is in pi's AGENTS.md."]
    failures.extend(
        f"the shared rule {name} is not in the system prompt."
        for name in rules
        if not (agent / "rules" / name).is_file()
        or _words((agent / "rules" / name).read_text(encoding="utf-8")) not in sent
    )
    skills = skill_names(agent / "skills") & _shared("skills")
    listed = set(re.findall(r"<skill>\s*<name>([^<]+)</name>", system))
    if not skills:
        failures.append("the copy's install holds no shared skill.")
    failures.extend(
        f"the installed skill {name} is not listed." for name in sorted(skills - listed)
    )
    return failures


def test_frontend_copy_loads() -> None:
    """Run the flow under pytest."""
    assert main() == 0  # ruff: ignore[assert]


if __name__ == "__main__":
    raise SystemExit(main())
