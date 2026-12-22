"""Install helpers read core frontend facts, so a frontend copy installs like it."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend

from llm_prompts.install import (
    _Agent,
    _codex_review_servers,
    _collect_content_srcs,
    _frontend_home,
    _install_agents,
    _pi_definitions,
    get_source_for_managed_file,
)

if TYPE_CHECKING:
    from pathlib import Path


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_frontend_home_is_the_folder_with_the_settings_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch, like=ClaudeCode)
    assert copy.base_path is not None
    assert copy.settings_file is not None
    monkeypatch.delenv(copy.base_dir_env or "", raising=False)
    with patch("llm_prompts.install.Path.home", return_value=tmp_path):
        home = _frontend_home(copy)
    assert home == tmp_path / copy.base_path
    assert (home / copy.settings_file).parent == home


def test_frontend_home_follows_the_base_dir_env_var(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    assert copy.base_dir_env is not None
    monkeypatch.setenv(copy.base_dir_env, str(tmp_path / "custom"))
    with patch("llm_prompts.install.Path.home", return_value=tmp_path / "home"):
        assert _frontend_home(copy) == tmp_path / "custom"


@pytest.mark.parametrize(
    ("like", "kept"), [(Pi, True), (Codex, False)], ids=["pi-like", "codex-like"]
)
def test_tool_only_rule_is_kept_where_the_session_checks_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, like: type, kept: bool
) -> None:
    copy = new_frontend(monkeypatch, like=like)
    _write(
        tmp_path / "rules" / "here.md",
        "---\nload_when: tool:ev-no-such-command\n---\n\n# Here\n",
    )
    agent = _Agent(name=copy.name, root_dir=tmp_path, dirs={})
    collected = _collect_content_srcs(agent, "rules", tmp_path / "rules", [], [])
    assert [name for name, _, _ in collected] == (["here.md"] if kept else [])


def test_review_servers_come_from_the_reviewer_of_a_codex_copy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch, like=Codex)
    reviewer = "---\nname: reviewer\nmcp_read_only: memory, docs\n---\n"
    _write(tmp_path / "shared" / "agents" / "reviewer.md", reviewer)
    assert _codex_review_servers(tmp_path, [], copy) == {"memory", "docs"}


def test_definitions_of_a_pi_copy_are_named_like_the_pi_ones(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    _write(tmp_path / "agents" / "good.md", "---\nname: good\n---\n\nBody.\n")

    def names(frontend: type) -> list[str]:
        definitions, _ = _pi_definitions(
            [tmp_path / "agents"], MagicMock(), MagicMock(), {}, frontend=frontend
        )
        return [name for name, _, _ in definitions]

    assert names(copy) == names(Pi) != []


def test_skipped_agent_is_kept_from_the_manifest_of_the_copy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch, like=ClaudeCode)
    src = _write(tmp_path / "src" / "architect.md", "---\nname: architect.md\n---\n")
    dest = _write(tmp_path / "dest" / "architect.md", "old")
    managed = _install_agents(
        [src.parent],
        dest.parent,
        frozenset({src.resolve()}),
        {copy.name: {"files": [str(dest)]}},
        agent_name=copy.name,
    )
    assert managed == {"architect.md"}


def test_shared_rule_of_a_pi_copy_resolves_to_its_source(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch, like=Pi, base_dir_env="ACME_AGENT_DIR")
    assert copy.base_dir_env is not None
    monkeypatch.setenv(copy.base_dir_env, str(tmp_path / "custom"))
    rule = _write(tmp_path / "root" / "shared" / "rules" / "git.md", "rule body")
    with (
        patch("llm_prompts.install.Path.home", return_value=tmp_path / "home"),
        patch("llm_prompts.cli._get_root_dir", return_value=tmp_path / "root"),
        patch("llm_prompts.install._discover_overlay_paths", return_value=[]),
    ):
        source = get_source_for_managed_file(str(tmp_path / "custom/rules/git.md"))
    assert source == str(rule)
