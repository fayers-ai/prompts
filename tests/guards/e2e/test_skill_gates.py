"""Each skill gate denies the agent's call through the hook binary until it is read."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from support.hooks.agent_call import (
    assert_blocked,
    pi_call,
    shell_call,
    use_fresh_home,
)

if TYPE_CHECKING:
    from pathlib import Path
    import subprocess

pytestmark = [pytest.mark.real_io, pytest.mark.usefixtures("session")]


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the hook a fresh home."""
    use_fresh_home(tmp_path, monkeypatch)


@pytest.fixture
def skills(tmp_path: Path) -> Path:
    """Return the installed pi skills directory the hook reads."""
    path = tmp_path / "agent" / "skills"
    path.mkdir(parents=True)
    return path


def install(skills: Path, key: str) -> None:
    """Install a skill or `<skill>/<part>.md` file with a marker body."""
    path = skills / (key if "/" in key else f"{key}/SKILL.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {key} text\n")


def attached_message(run: subprocess.CompletedProcess[str]) -> str | None:
    """Return the text a run that went ahead attached, or None when it attached none."""
    assert run.returncode == 0, run
    if not run.stdout.startswith("{"):
        return run.stdout or None
    message: str | None = json.loads(run.stdout)["message"]
    return message


def test_a_command_needs_its_skill_part(skills: Path, tmp_path: Path) -> None:
    install(skills, "git-usage/tidy.md")
    command = "git rebase -i --autosquash HEAD~2"
    message = attached_message(shell_call(command, tmp_path))
    assert message is not None
    assert "# git-usage/tidy.md text" in message
    assert attached_message(shell_call(command, tmp_path)) is None


def test_an_edit_needs_its_skill_part(skills: Path, tmp_path: Path) -> None:
    install(skills, "llm-prompts/edit.md")
    path = tmp_path / "repo" / "src" / "prompts" / "shared" / "rules" / "probe.md"
    target: dict[str, object] = {"path": str(path), "content": "x\n"}
    message = attached_message(pi_call("write", target, tmp_path))
    assert message is not None
    assert "# llm-prompts/edit.md text" in message
    assert attached_message(pi_call("write", target, tmp_path)) is None


def test_a_blocking_command_skill_blocks(skills: Path, tmp_path: Path) -> None:
    install(skills, "probe")
    manifest = {"probe-tool": [{"skill": "probe", "block": True}]}
    (skills / "skill-commands.json").write_text(json.dumps(manifest))
    run = shell_call("probe-tool --go", tmp_path)
    assert_blocked(run, "MUST use the `probe` skill")
    assert "# probe text" in run.stderr
