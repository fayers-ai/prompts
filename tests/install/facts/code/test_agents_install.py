"""Agent install translates definitions through the frontend's core agent dialect."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend
import yaml

from llm_prompts.frontends import source_dir
from llm_prompts.install import (
    AGENT_CLASSES,
    main as install_main,
)

if TYPE_CHECKING:
    from pathlib import Path

    from fai_core import Frontend

AGENT = "odd"


def _overlay(tmp_path: Path, frontmatter: str, **files: str) -> Path:
    """Build an overlay root with the shared agent `odd` and the extra files by path."""
    overlay = tmp_path / "overlay"
    agents = overlay / "shared" / "agents"
    agents.mkdir(parents=True)
    (agents / f"{AGENT}.md").write_text(
        f"---\nname: {AGENT}\n{frontmatter}\n---\n\nbody\n", encoding="utf-8"
    )
    for path, text in files.items():
        target = overlay / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return overlay


def _install(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    copy: type[Frontend],
    like: type[Frontend],
    overlay: Path,
) -> tuple[Path, str | None]:
    """Run a full install for `copy` and return the fake home and the result."""
    home = tmp_path / "home"
    home.mkdir()
    if copy.base_dir_env:
        monkeypatch.delenv(copy.base_dir_env, raising=False)
    monkeypatch.setitem(AGENT_CLASSES, copy.name, AGENT_CLASSES[like.name])
    with (
        patch("llm_prompts.install.Path.home", return_value=home),
        patch("llm_prompts.install.shutil.which", return_value=None),
        patch("llm_prompts.install._discover_overlay_paths", return_value=[overlay]),
        patch(
            "llm_prompts.render.manifest.manifest_path",
            return_value=tmp_path / "installed.json",
        ),
    ):
        return home, install_main([copy.name])


def _installed(home: Path, filename: str = f"{AGENT}.md") -> dict[str, Any]:
    """Parse the frontmatter of the installed agent file `filename`."""
    found = sorted(home.rglob(filename))
    assert found, f"{filename} was not installed under {home}"
    text = found[0].read_text(encoding="utf-8")
    return dict(yaml.safe_load(text.split("---\n")[1]))


def _native(frontend: type[Frontend], claude_tool: str) -> str:
    """Return `frontend`'s native tool for the role of Claude Code's `claude_tool`."""
    role = next(r for r, name in ClaudeCode.native_tools.items() if name == claude_tool)
    return frontend.native_tools[role]


def _dialect_key(frontend: type[Frontend], key: str) -> str | None:
    assert frontend.agent_dialect is not None
    return frontend.agent_dialect.native_key(key)


@pytest.mark.usefixtures("core_tree")
def test_full_install_writes_the_copys_native_tool_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    overlay = _overlay(tmp_path, "tools: Read, Glob")
    home, _ = _install(tmp_path, monkeypatch, copy, Pi, overlay)
    tools = _installed(home)["tools"]
    assert tools == [_native(copy, "Read"), _native(copy, "Glob")]


@pytest.mark.usefixtures("core_tree")
def test_spawn_tool_is_the_one_the_copys_dialect_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    assert copy.agent_dialect is not None
    overlay = _overlay(tmp_path, "tools: Agent, Read")
    home, _ = _install(tmp_path, monkeypatch, copy, Pi, overlay)
    assert _installed(home)["tools"] == [
        copy.agent_dialect.spawn_tool,
        _native(copy, "Read"),
    ]


@pytest.mark.usefixtures("core_tree")
def test_key_the_dialect_renames_keeps_its_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    renamed = _dialect_key(copy, "disallowedTools")
    assert renamed
    assert renamed != "disallowedTools"
    overlay = _overlay(tmp_path, "disallowedTools: Bash")
    home, _ = _install(tmp_path, monkeypatch, copy, Pi, overlay)
    frontmatter = _installed(home)
    assert "disallowedTools" not in frontmatter
    assert frontmatter[renamed] == [_native(copy, "Bash")]


@pytest.mark.usefixtures("core_tree")
def test_key_the_dialect_drops_is_not_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    assert _dialect_key(copy, "color") is None
    overlay = _overlay(tmp_path, "color: blue")
    home, _ = _install(tmp_path, monkeypatch, copy, Pi, overlay)
    assert "color" not in _installed(home)


@pytest.mark.usefixtures("core_tree")
def test_claude_code_copy_keeps_the_source_tools_and_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=ClaudeCode)
    overlay = _overlay(
        tmp_path, "tools: Read, Glob, Agent\ndisallowedTools: Bash\ncolor: blue"
    )
    home, _ = _install(tmp_path, monkeypatch, copy, ClaudeCode, overlay)
    frontmatter = _installed(home)
    assert frontmatter["tools"] == "Read, Glob, Agent"
    assert frontmatter["disallowedTools"] == "Bash"
    assert frontmatter["color"] == "blue"


@pytest.mark.usefixtures("core_tree")
def test_tier_model_comes_from_the_copys_own_source_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    models = source_dir(tmp_path / "overlay", copy) / "agent-models.json"
    overlay = _overlay(
        tmp_path,
        "generate_variants: haiku-low",
        **{str(models.relative_to(tmp_path / "overlay")): '{"haiku": "acme/small"}'},
    )
    home, _ = _install(tmp_path, monkeypatch, copy, Pi, overlay)
    assert _installed(home, f"{AGENT}-haiku-low.md")["model"] == "acme/small"


@pytest.mark.usefixtures("core_tree")
def test_delegate_skill_resolves_from_the_copys_own_skills_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    skill = source_dir(tmp_path / "overlay", copy) / "skills" / "acme-only" / "SKILL.md"
    overlay = _overlay(
        tmp_path,
        "subagent_skills: acme-only",
        **{str(skill.relative_to(tmp_path / "overlay")): "---\nname: acme-only\n---\n"},
    )
    home, _ = _install(tmp_path, monkeypatch, copy, Pi, overlay)
    assert _installed(home)["skills"] == ["acme-only"]


@pytest.mark.usefixtures("core_tree")
def test_pi_skills_frontmatter_key_installs_the_skills_and_warns(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    skill = source_dir(tmp_path / "overlay", copy) / "skills" / "acme-only" / "SKILL.md"
    overlay = _overlay(
        tmp_path,
        "pi_skills: acme-only",
        **{str(skill.relative_to(tmp_path / "overlay")): "---\nname: acme-only\n---\n"},
    )
    home, result = _install(tmp_path, monkeypatch, copy, Pi, overlay)
    err = capsys.readouterr().err
    assert result is None
    assert _installed(home)["skills"] == ["acme-only"]
    assert "pi_skills" in err
    assert "subagent_skills" in err
    assert "odd.md" in err


@pytest.mark.usefixtures("core_tree")
def test_pi_skills_additions_key_installs_the_skills_and_warns(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    root = source_dir(tmp_path / "overlay", copy)
    skill = root / "skills" / "acme-only" / "SKILL.md"
    additions = root / "agent-additions.json"
    overlay = _overlay(
        tmp_path,
        "",
        **{
            str(skill.relative_to(tmp_path / "overlay")): "---\nname: acme-only\n---\n",
            str(additions.relative_to(tmp_path / "overlay")): json.dumps(
                {AGENT: {"pi_skills": ["acme-only"]}}
            ),
        },
    )
    home, result = _install(tmp_path, monkeypatch, copy, Pi, overlay)
    err = capsys.readouterr().err
    assert result is None
    assert _installed(home)["skills"] == ["acme-only"]
    assert err.count("agent-additions.json: key 'pi_skills' is deprecated") == 1
    assert "pi_skills" in err
    assert "subagent_skills" in err
