"""Rule install follows the frontend's core rules layout, not a per-frontend class."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING
from unittest.mock import patch

from fai_core import InstallKind
from fai_core.definitions.ai.frontends.antigravity import Antigravity
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.kiro import Kiro
from fai_core.definitions.ai.frontends.opencode import Opencode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend
from support.install.home import install_into

from llm_prompts.install import _Agent

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from fai_core import Frontend

    from llm_prompts.render.manifest import AgentManifest

pytestmark = pytest.mark.usefixtures("_rule_cache")

SCOPED = "---\npaths: '**/*.py'\n---\n\n# scoped\n\nscoped body\n"


@pytest.fixture
def _rule_cache(tmp_path: Path) -> Iterator[None]:
    with patch(
        "llm_prompts.render.manifest.rendered_rules_dir",
        return_value=tmp_path / "cache",
    ):
        yield


def _rule(directory: Path, name: str, content: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(content, encoding="utf-8")
    return path


def _agent(tmp_path: Path, copy: type[Frontend]) -> _Agent:
    root = tmp_path / "prompts"
    _rule(root / "shared" / "rules", "coding.md", "# coding\n\ncoding body\n")
    _rule(root / "shared" / "rules", "000-canary.md", "# canary\n\ncanary body\n")
    (root / copy.name).mkdir(parents=True, exist_ok=True)
    dirs = {copy.name: {"rules": tmp_path / "home" / "rules"}}
    return _Agent(name=copy.name, root_dir=root, dirs=dirs)


def _install_rules(
    agent: _Agent, previous: dict[str, AgentManifest] | None = None
) -> set[str]:
    return agent.install_rules(
        agent.root_dir / "shared" / "rules", [], [], frozenset(), previous
    )


def _full_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, frontend: type[Frontend]
) -> set[str]:
    home = tmp_path / "home"
    home.mkdir(parents=True)
    install_into(tmp_path, monkeypatch, frontend, home, [])
    rules = home / frontend.install_paths[InstallKind.RULES]
    return {path.name for path in rules.glob("*.md")}


@pytest.mark.usefixtures("core_tree")
@pytest.mark.parametrize("like", [Antigravity, ClaudeCode, Codex, Kiro, Opencode, Pi])
def test_full_install_of_a_copy_writes_the_rule_files_of_the_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, like: type[Frontend]
) -> None:
    copy = new_frontend(monkeypatch, like=like)
    monkeypatch.setattr(
        _Agent, "agent_src", lambda self, subdir: self.root_dir / like.name / subdir
    )
    original = _full_install(tmp_path / "original", monkeypatch, like)
    copied = _full_install(tmp_path / "copy", monkeypatch, copy)
    assert original
    assert copied == original


def test_joined_layout_writes_one_file_holding_every_rule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Codex)
    agent = _agent(tmp_path, copy)
    joined = copy.rules_layout.joined_file
    assert joined
    installed = _install_rules(agent)
    rules_dir = agent.dest_dir("rules")
    assert installed == {joined}
    assert [p.name for p in rules_dir.iterdir()] == [joined]
    text = (rules_dir / joined).read_text(encoding="utf-8")
    assert "canary body" in text
    assert "coding body" in text


def test_scoped_apart_layout_leaves_scoped_rules_out_of_the_joined_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=ClaudeCode)
    agent = _agent(tmp_path, copy)
    _rule(agent.root_dir / "shared" / "rules", "scoped.md", SCOPED)
    joined = copy.rules_layout.joined_file
    assert joined
    _install_rules(agent)
    rules_dir = agent.dest_dir("rules")
    text = (rules_dir / joined).read_text(encoding="utf-8")
    assert "coding body" in text
    assert "scoped body" not in text
    assert "scoped body" in (rules_dir / "scoped.md").read_text(encoding="utf-8")


def test_layout_without_a_joined_file_writes_each_rule_apart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Kiro)
    agent = _agent(tmp_path, copy)
    assert copy.rules_layout.joined_file is None
    _install_rules(agent)
    names = sorted(p.name for p in agent.dest_dir("rules").iterdir())
    assert names == ["000-canary.md", "coding.md"]


def test_rule_named_like_the_joined_file_in_any_case_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=ClaudeCode)
    agent = _agent(tmp_path, copy)
    joined = copy.rules_layout.joined_file
    assert joined
    clash = joined.upper().replace(".MD", ".md")
    _rule(agent.root_dir / "shared" / "rules", clash, SCOPED)
    with pytest.raises(RuntimeError, match=re.escape(clash)):
        _install_rules(agent)


def test_joined_file_not_in_the_previous_manifest_is_never_overwritten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=ClaudeCode)
    agent = _agent(tmp_path, copy)
    joined = copy.rules_layout.joined_file
    assert joined
    existing = _rule(agent.dest_dir("rules"), joined, "mine")
    with pytest.raises(RuntimeError, match=re.escape(joined)):
        _install_rules(agent, {copy.name: {"files": []}})
    assert existing.read_text(encoding="utf-8") == "mine"


def test_joined_file_is_kept_when_a_rule_is_skipped_with_no_cached_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Codex)
    agent = _agent(tmp_path, copy)
    joined = copy.rules_layout.joined_file
    assert joined
    existing = _rule(agent.dest_dir("rules"), joined, "previous install")
    skipped = agent.root_dir / "shared" / "rules" / "coding.md"
    agent.install_rules(skipped.parent, [], [], frozenset({skipped.resolve()}), None)
    assert existing.read_text(encoding="utf-8") == "previous install"
