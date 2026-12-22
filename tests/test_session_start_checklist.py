"""Tests for the session-start skill's checklist script."""

from __future__ import annotations

import runpy
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from fai_core import FrontendCapability
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend, render_text
from support.frontends.features_stub import features_stub

pytestmark = pytest.mark.real_io

GIT = shutil.which("git") or "git"
_SCRIPT = (
    Path(__file__).parent.parent
    / "src/llm_prompts/prompts/shared/skills/session-start/checklist.py"
)


@pytest.fixture
def checklist(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> Callable[..., list[str]]:
    """Run the script's main from an empty directory and return its printed lines."""
    main = runpy.run_path(str(_SCRIPT))["main"]
    monkeypatch.chdir(tmp_path)

    def run(*args: str) -> list[str]:
        assert main(list(args)) == 0
        return capsys.readouterr().out.splitlines()

    return run


def test_prints_nothing_when_no_step_applies(
    checklist: Callable[..., list[str]],
) -> None:
    assert checklist("--hooked") == []


def test_handoff_in_the_git_root_replaces_all_steps_unless_hooked(
    checklist: Callable[..., list[str]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / "HANDOFF.md").write_text("")
    (tmp_path / "sub").mkdir()
    monkeypatch.chdir(tmp_path / "sub")

    assert checklist() == ["1. Run the `pickup` skill and stop."]
    assert "pickup" not in "".join(checklist("--hooked"))


def test_handoff_above_the_git_root_is_found(
    checklist: Callable[..., list[str]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    (tmp_path / "HANDOFF.md").write_text("")
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    monkeypatch.chdir(repo)

    assert checklist() == ["1. Run the `pickup` skill and stop."]


def test_steps_follow_the_flags_in_order(
    checklist: Callable[..., list[str]], tmp_path: Path
) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / "RULES.md").write_text("")

    steps = checklist("--outstanding", "--updates")

    markers = (
        "RULES.md",
        "read_graph",
        "projects=",
        "ONE table",
        "source updates",
        "`todos` skill",
        "--no-merged",
    )
    assert all(m in s for m, s in zip(markers, steps, strict=True))


def test_everywhere_searches_every_project(
    checklist: Callable[..., list[str]],
) -> None:
    (search, *_) = checklist("--hooked", "--everywhere")

    assert "projects=" not in search


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        [GIT, "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Create a git repo whose `main` branch holds one commit."""
    _git(tmp_path, "init", "-b", "main")
    _git(tmp_path, "commit", "--allow-empty", "-m", "base")
    return tmp_path


def test_unmerged_branches_are_listed_in_the_step(
    checklist: Callable[..., list[str]], repo: Path
) -> None:
    _git(repo, "switch", "-c", "feature")
    _git(repo, "commit", "--allow-empty", "-m", "wip")
    _git(repo, "switch", "main")

    step = "\n".join(checklist("--hooked"))

    assert step.startswith("1. These branches")
    assert "feature" in step
    assert "wip" in step
    assert "run `git branch" not in step


def test_no_branch_step_is_printed_where_every_branch_is_merged(
    checklist: Callable[..., list[str]], repo: Path
) -> None:
    assert checklist("--hooked") == []


_SKILL = _SCRIPT.with_name("SKILL.md")


def _script_lines(rendered: str) -> list[str]:
    """Return the inject_script frontmatter line and the bash command line."""
    lines = [
        line
        for line in rendered.splitlines()
        if "inject_script:" in line or line.startswith('python3 "')
    ]
    assert len(lines) == 2
    return lines


@pytest.mark.real_prompts
def test_skill_passes_hooked_where_the_frontend_ships_startup_blocks() -> None:
    rendered = render_text(
        _SKILL.read_text(encoding="utf-8"),
        Pi,
        features_stub(features=("startup-blocks",)),
    )

    assert all("--hooked" in line for line in _script_lines(rendered))


@pytest.mark.real_prompts
def test_skill_passes_no_hooked_for_hooks_without_startup_blocks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = new_frontend(monkeypatch, ClaudeCode)
    assert FrontendCapability.HOOKS in frontend.capabilities

    source = _SKILL.read_text(encoding="utf-8")

    rendered = render_text(source, frontend, features_stub())

    assert not any("--hooked" in line for line in _script_lines(rendered))


@pytest.mark.real_prompts
def test_skill_passes_no_hooked_for_codex_with_its_shipped_features() -> None:
    rendered = render_text(_SKILL.read_text(encoding="utf-8"), Codex)

    assert not any("--hooked" in line for line in _script_lines(rendered))
