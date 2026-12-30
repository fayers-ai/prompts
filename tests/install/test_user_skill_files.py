"""A user's own files in an installed skill folder survive an update."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
import pytest
from support.install.core_tree import write_tree
from support.install.home import install_into

from llm_prompts.install import _install_plugin_skills, uninstall

if TYPE_CHECKING:
    from collections.abc import Callable


@pytest.fixture
def _installed_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("llm_prompts.install._running_as_installed_tool", lambda: True)


def _files(folder: Path) -> list[str]:
    return sorted(
        p.relative_to(folder).as_posix() for p in folder.rglob("*") if not p.is_dir()
    )


@pytest.mark.usefixtures("_installed_tool")
def test_removing_a_v1_skill_keeps_only_the_users_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    home = tmp_path / "home"
    skills = home / ".claude" / "skills"
    for name, part in (("todos", "work-cap.md"), ("eagle-vision", "plan/criteria.md")):
        write_tree(
            skills / name, {"SKILL.md": "v1", ".llm-prompts": name, part: "part"}
        )
    (skills / "todos" / "find_todos.py").symlink_to(
        tmp_path / "clone" / "skills" / "todos" / "find_todos.py"
    )
    own = tmp_path / "dotfiles" / "todos" / "linked.md"
    write_tree(own.parent, {own.name: "mine"})
    (skills / "todos" / "linked.md").symlink_to(own)
    write_tree(skills / "todos", {"local.md": "mine", "notes/a.md": "mine"})
    (tmp_path / "installed.json").write_text(
        json.dumps(
            {
                "agents": {
                    ClaudeCode.name: {
                        "files": [str(skills / "todos"), str(skills / "eagle-vision")]
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    install_into(tmp_path, monkeypatch, ClaudeCode, home, [])

    assert not (skills / "eagle-vision").exists()
    assert _files(skills / "todos") == ["linked.md", "local.md", "notes/a.md"]
    kept = [line for line in capsys.readouterr().err.splitlines() if "Kept" in line]
    assert len(kept) == 1
    assert "linked.md, local.md, notes/a.md" in kept[0]


@pytest.mark.usefixtures("_installed_tool")
def test_updating_then_dropping_a_skill_keeps_the_users_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    overlay = tmp_path / "overlay"
    source = overlay / "shared" / "skills" / "todos"
    write_tree(
        source,
        {
            "SKILL.md": "---\nname: todos\ndescription: Todos.\n---\n",
            "data": "",
            "old.md": "old",
            "parts/new.md": "new",
            "tool.py": "",
        },
    )
    skill = home / ".claude" / "skills" / "todos"
    install_into(tmp_path, monkeypatch, ClaudeCode, home, [overlay])
    # v1's todos skill had a work-cap.md.
    write_tree(skill, {"parts/mine.md": "mine", "work-cap.md": "mine"})

    (source / "old.md").unlink()
    (source / "data").unlink()
    write_tree(source, {"data/a.json": "{}"})
    install_into(tmp_path, monkeypatch, ClaudeCode, home, [overlay])

    assert _files(skill) == [
        ".llm-prompts",
        "SKILL.md",
        "data/a.json",
        "parts/mine.md",
        "parts/new.md",
        "tool.py",
        "work-cap.md",
    ]

    install_into(tmp_path, monkeypatch, ClaudeCode, home, [])

    assert _files(skill) == ["parts/mine.md", "work-cap.md"]


def _install_todos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, parts: list[str]
) -> Path:
    """Install a todos skill with ``parts``, and add a user file named like a v1 one."""
    overlay = tmp_path / "overlay"
    write_tree(
        overlay / "shared" / "skills" / "todos",
        {
            "SKILL.md": "---\nname: todos\ndescription: Todos.\n---\n",
            **dict.fromkeys(parts, "part"),
        },
    )
    home = tmp_path / "home"
    install_into(tmp_path, monkeypatch, ClaudeCode, home, [overlay])
    skill = home / ".claude" / "skills" / "todos"
    write_tree(skill, {"work-cap.md": "mine"})
    return skill


@pytest.mark.usefixtures("_installed_tool")
def test_the_next_run_finishes_a_stopped_skill_removal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    skill = _install_todos(
        tmp_path, monkeypatch, [f"part-{number}.md" for number in range(20)]
    )
    unlink: Callable[..., None] = Path.unlink

    def stop_at_last_installed_file(path: Path, missing_ok: bool = False) -> None:
        if path.parent == skill and len(_files(skill)) == 2:
            raise PermissionError(path)
        unlink(path, missing_ok=missing_ok)

    with monkeypatch.context() as patched:
        patched.setattr(Path, "unlink", stop_at_last_installed_file)
        with pytest.raises(PermissionError):
            install_into(tmp_path, monkeypatch, ClaudeCode, tmp_path / "home", [])
    assert len(_files(skill)) == 2

    install_into(tmp_path, monkeypatch, ClaudeCode, tmp_path / "home", [])

    assert _files(skill) == ["work-cap.md"]


@pytest.mark.usefixtures("_installed_tool")
def test_uninstall_keeps_and_names_the_users_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    skill = _install_todos(tmp_path, monkeypatch, ["part.md"])
    monkeypatch.setattr(
        "llm_prompts.render.manifest.manifest_path", lambda: tmp_path / "installed.json"
    )
    monkeypatch.setattr("llm_prompts.install.Path.home", lambda: tmp_path / "home")

    uninstall([ClaudeCode.name])

    assert _files(skill) == ["work-cap.md"]
    kept = [line for line in capsys.readouterr().err.splitlines() if "Kept" in line]
    assert len(kept) == 1
    assert "work-cap.md" in kept[0]


def test_a_plugin_skill_installs_beside_the_users_files(tmp_path: Path) -> None:
    source = tmp_path / "checkout" / "acme"
    write_tree(source, {"SKILL.md": "# Acme\n"})
    skills = tmp_path / "skills"
    write_tree(skills / "acme", {"local.md": "mine"})

    _install_plugin_skills([("acme", source, {})], skills, ClaudeCode.name, set())

    assert (skills / "acme" / "local.md").read_text(encoding="utf-8") == "mine"
    assert (skills / "acme" / "SKILL.md").read_text(encoding="utf-8") == "# Acme\n"
