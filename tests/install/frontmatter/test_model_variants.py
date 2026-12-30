"""Tests for the frontend-neutral ``extra_variants`` agent frontmatter key."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import TYPE_CHECKING

from conftest import installed_agent_home
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend
from test_install_pi import _install

from llm_prompts import frontends
from llm_prompts.install import _expand_agent_variants

if TYPE_CHECKING:
    from collections.abc import Iterator

PROMPTS = Path(__file__).parents[3] / "src" / "llm_prompts" / "prompts"
ROLES = ("worker", "surveyor", "reasoner")
MODELS = {"terra": "acme/terra", "luna": "acme/luna", "sol": "acme/sol"}


def _tokens(source: Path, key: str) -> list[str]:
    """Read the comma-separated tokens a source's frontmatter holds under ``key``."""
    match = re.search(rf"^{key}: *(.+)$", source.read_text("utf-8"), re.MULTILINE)
    return match.group(1).replace(" ", "").split(",") if match else []


def _efforts(tokens: list[str]) -> dict[str, set[str]]:
    """Group ``<model>-<effort>`` tokens into each model's efforts."""
    grouped: dict[str, set[str]] = {}
    for token in tokens:
        model, _, effort = token.partition("-")
        grouped.setdefault(model, set()).add(effort)
    return grouped


def _scout(directory: Path, frontmatter: str) -> Path:
    """Write a variant template agent with the given extra frontmatter line."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "scout.md"
    path.write_text(
        "---\nname: scout\ndescription: Scouts.\ngenerate_variants: sonnet-low\n"
        f"{frontmatter}\n---\n\nYou scout.\n",
        encoding="utf-8",
    )
    return path


def _resolve(alias: str) -> str:
    return MODELS.get(alias, alias)


@pytest.fixture
def claude_home(tmp_path: Path) -> Iterator[Path]:
    """Run `install claude-code` into a fake home."""
    yield from installed_agent_home(tmp_path, ClaudeCode.name)


def test_no_agent_source_names_a_frontend_extra_variants_key() -> None:
    keys = {f"{name.replace('-', '_')}_extra_variants" for name in frontends.names()}

    found = {
        (path.name, key)
        for path in PROMPTS.glob("**/agents/*.md")
        for key in keys
        if re.search(rf"^{key}:", path.read_text("utf-8"), re.MULTILINE)
    }

    assert found == set()


@pytest.mark.usefixtures("core_tree")
def test_pi_roles_list_the_generated_and_extra_variants(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, core_prompts: Path
) -> None:
    monkeypatch.delenv("PI_CODING_AGENT_DIR", raising=False)
    overlay = tmp_path / "overlay"
    (overlay / Pi.name).mkdir(parents=True)
    (overlay / Pi.name / "agent-models.json").write_text(json.dumps(MODELS), "utf-8")
    home = tmp_path / "home"

    _install(home, tmp_path / "installed.json", [overlay])

    variants = json.loads((home / ".pi/agent/agent-role-variants.json").read_text())
    for role in ROLES:
        source = core_prompts / "shared" / "agents" / f"{role}.md"
        extra = _efforts(_tokens(source, "extra_variants"))
        assert extra
        for model, efforts in extra.items():
            assert set(variants[role][model]["efforts"]) == efforts
        for model in _efforts(_tokens(source, "generate_variants")):
            assert variants[role][model]["efforts"]


@pytest.mark.usefixtures("core_tree")
def test_claude_code_installs_one_file_per_generated_variant(
    claude_home: Path, core_prompts: Path
) -> None:
    agents = claude_home / ".claude" / "agents"
    sources = {
        "worker": core_prompts / "shared" / "agents" / "worker.md",
        "surveyor": core_prompts / "shared" / "agents" / "surveyor.md",
        "reasoner": core_prompts / "shared" / "agents" / "reasoner.md",
        "coordinator": core_prompts / ClaudeCode.name / "agents" / "coordinator.md",
    }

    for role, source in sources.items():
        installed = {path.name for path in agents.glob(f"{role}-*.md")}
        assert installed == {
            f"{role}-{token}.md" for token in _tokens(source, "generate_variants")
        }


def test_extra_variant_the_resolver_leaves_unchanged_is_skipped_quietly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src = _scout(tmp_path, "extra_variants: luna-medium")

    generated = dict(_expand_agent_variants(src, lambda alias: alias, None, Pi.name))

    assert set(generated) == {"scout-sonnet-low.md"}
    assert capsys.readouterr().err == ""


def test_malformed_extra_variant_is_warned_about_and_skipped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src = _scout(tmp_path, "extra_variants: terra")

    generated = dict(_expand_agent_variants(src, _resolve, None, Pi.name))

    assert set(generated) == {"scout-sonnet-low.md"}
    assert "terra" in capsys.readouterr().err


def test_copy_of_pi_under_a_new_name_gets_the_same_variants(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = _scout(tmp_path, "extra_variants: terra-low,terra-high")
    copy = new_frontend(monkeypatch, like=Pi)

    pi = dict(_expand_agent_variants(src, _resolve, None, Pi.name))
    acme = dict(_expand_agent_variants(src, _resolve, None, copy.name))

    assert acme == pi
    assert "scout-terra-low.md" in acme
