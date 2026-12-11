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


def test_a_command_needs_its_skill_part(skills: Path, tmp_path: Path) -> None:
    install(skills, "git-usage/tidy.md")
    command = "git rebase -i --autosquash HEAD~2"
    run = shell_call(command, tmp_path)
    assert_blocked(run, "MUST use the `git-usage/tidy.md` skill part")
    assert "# git-usage/tidy.md text" in run.stderr
    assert shell_call(command, tmp_path).returncode == 0


def test_an_edit_needs_its_skill_part(skills: Path, tmp_path: Path) -> None:
    install(skills, "llm-prompts/edit.md")
    path = tmp_path / "repo" / "src" / "prompts" / "shared" / "rules" / "probe.md"
    target: dict[str, object] = {"path": str(path), "content": "x\n"}
    assert_blocked(
        pi_call("write", target, tmp_path),
        "MUST use the `llm-prompts/edit.md` skill part",
    )


def test_a_blocking_command_skill_blocks(skills: Path, tmp_path: Path) -> None:
    install(skills, "probe")
    manifest = {"probe-tool": [{"skill": "probe", "block": True}]}
    (skills / "skill-commands.json").write_text(json.dumps(manifest))
    run = shell_call("probe-tool --go", tmp_path)
    assert_blocked(run, "MUST use the `probe` skill")
    assert "# probe text" in run.stderr
