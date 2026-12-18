"""Live handoff skills rendered for herdr-core (`hc`) and Herdr."""

from __future__ import annotations

import os
import shutil
from typing import TYPE_CHECKING, Any

from conftest import _REAL_WHICH
from fai_core.definitions.ai.frontends.pi import Pi
import pytest

from llm_prompts.install import (
    _install_skills,
    _parse_roles,
    prompts_dir,
)
from llm_prompts.render.template import substitute_template

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.platform_specific

SKILLS = prompts_dir("llm_prompts") / "shared" / "skills"


@pytest.fixture
def hc_stub(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, herdr_off_path: None
) -> None:
    """Put an `hc` stub on PATH and keep `herdr` and `pi` hidden."""
    bin_dir = tmp_path / "stub-bin"
    bin_dir.mkdir()
    stub = bin_dir / "hc"
    stub.write_text("#!/bin/sh\n", encoding="utf-8")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    def which(name: str, *args: Any, **kwargs: Any) -> str | None:
        return None if name in ("herdr", "pi") else _REAL_WHICH(name, *args, **kwargs)

    monkeypatch.setattr(shutil, "which", which)


def _install(tmp_path: Path, agent: str) -> Path:
    _install_skills(
        [SKILLS],
        tmp_path / "agents" / "skills",
        agent,
        prompts_dir("llm_prompts") / agent / "vars.json",
    )
    return tmp_path / "agents" / "skills"


@pytest.mark.parametrize("agent", ["claude-code", "pi"])
@pytest.mark.usefixtures("hc_stub")
def test_with_hc_on_path_the_new_session_opens_as_a_split_of_this_tab(
    tmp_path: Path, agent: str
) -> None:
    skills = _install(tmp_path, agent)
    live = (skills / "handoff" / "live.md").read_text(encoding="utf-8")

    assert "/live.md`" in (skills / "handoff" / "SKILL.md").read_text(encoding="utf-8")
    assert "hc run --bg --outlive-parent --no-notify" in live
    assert "--label herdr.space=" in live
    assert "hc attach" in live
    assert "herdr agent" not in live
    assert 'hc send <id> "HANDOFF-ACK <id>"' in (
        skills / "pickup" / "SKILL.md"
    ).read_text(encoding="utf-8")


@pytest.mark.usefixtures("herdr_stub")
def test_with_only_herdr_on_path_the_skills_name_no_hc_command(tmp_path: Path) -> None:
    skills = _install(tmp_path, Pi.name)

    for text in (
        (skills / "handoff" / "live.md").read_text(encoding="utf-8"),
        (skills / "pickup" / "SKILL.md").read_text(encoding="utf-8"),
    ):
        assert "`hc " not in text


@pytest.mark.usefixtures("hc_stub")
def test_pi_names_only_hc_for_cross_session_messaging_with_only_hc() -> None:
    src = prompts_dir("llm_prompts") / "shared" / "rules" / "cross-session.md"
    text = substitute_template(
        str(src), str(prompts_dir("llm_prompts") / "pi" / "vars.json")
    )

    assert "`hc send` reaches" in text
    assert "herdr agent prompt" not in text
    assert _parse_roles(text, "rules/cross-session.md") == {
        "main",
        "when:any:tool:herdr|tool:hc",
    }
