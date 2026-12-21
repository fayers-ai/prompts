"""Rules and skills that only an internal overlay ships are tagged and listed."""

from __future__ import annotations

import importlib.metadata
from importlib.metadata import EntryPoint
import sys
from typing import TYPE_CHECKING

import pytest

from llm_prompts import frontends
from llm_prompts.install import _install_skills, _rendered_content, prompts_dir
from llm_prompts.render.overlay import (
    PUBLIC_OVERLAY_MARKER,
    internal_overlays,
    internal_source_names,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = pytest.mark.real_prompts

OWNER = "acme"


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def overlay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    package = tmp_path / "pkgs/acme_overlay"
    _write(package / "__init__.py", "")
    root = package / "prompts"
    _write(root / "shared/rules/acme-only.md", "# Acme only\nBody\n")
    _write(root / "shared/rules/git.md", "# Git\nBody\n")
    _write(
        root / "shared/skills/acme-skill/SKILL.md",
        "---\nname: acme-skill\ndescription: Do acme things.\n---\n# Acme\n",
    )
    _write(
        root / "shared/skills/tdd/SKILL.md",
        "---\nname: tdd\ndescription: Override.\n---\n# TDD\n",
    )
    monkeypatch.syspath_prepend(str(tmp_path / "pkgs"))
    entry = EntryPoint(name=OWNER, value="acme_overlay", group="llm_prompts")
    real = importlib.metadata.entry_points
    monkeypatch.setattr(
        "importlib.metadata.entry_points",
        lambda group: [entry] if group == "llm_prompts" else real(group=group),
    )
    monkeypatch.delitem(sys.modules, "acme_overlay", raising=False)
    prompts_dir.cache_clear()
    internal_overlays.cache_clear()
    frontends._load_installed.cache_clear()
    yield root
    prompts_dir.cache_clear()
    internal_overlays.cache_clear()
    frontends._load_installed.cache_clear()


def _installed(overlay: Path, tmp_path: Path) -> str:
    vars_path = _write(tmp_path / "vars.json", "{}")
    _install_skills(
        [overlay / "shared/skills"], tmp_path / "agents" / "skills", "pi", vars_path
    )
    rules = [
        _rendered_content(overlay / f"shared/rules/{name}.md", vars_path, "pi")
        for name in ("acme-only", "git")
    ]
    skills = [
        (tmp_path / f"agents/skills/{name}/SKILL.md").read_text(encoding="utf-8")
        for name in ("acme-skill", "tdd")
    ]
    return "".join(rules + skills)


def test_overlay_only_sources_are_tagged_and_listed(
    overlay: Path, tmp_path: Path
) -> None:
    installed = _installed(overlay, tmp_path)

    assert f"# Acme only (internal to {OWNER})\n" in installed
    assert "# Git\n" in installed
    assert f"description: Do acme things. (internal to {OWNER})\n" in installed
    assert "description: Override.\n" in installed
    assert internal_source_names([overlay]) == ["acme-only", "acme-skill"]


def test_public_overlay_is_not_tagged(overlay: Path, tmp_path: Path) -> None:
    _write(overlay / PUBLIC_OVERLAY_MARKER, "")

    assert "internal to" not in _installed(overlay, tmp_path)
    assert internal_source_names([overlay]) == []


def test_own_package_overlay_is_not_internal(monkeypatch: pytest.MonkeyPatch) -> None:
    entry = EntryPoint(name="hooks", value="cline_hooks", group="llm_prompts")
    real = importlib.metadata.entry_points
    monkeypatch.setattr(
        "importlib.metadata.entry_points",
        lambda group: [entry] if group == "llm_prompts" else real(group=group),
    )
    internal_overlays.cache_clear()
    try:
        assert internal_overlays() == ()
        assert internal_source_names([prompts_dir("cline_hooks")]) == []
    finally:
        internal_overlays.cache_clear()
