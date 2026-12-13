"""Tests for the core frontend loader."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from fai_core import FileFormat, Frontend, InstallKind

from llm_prompts import frontends

if TYPE_CHECKING:
    from collections.abc import Mapping


def test_names_are_sorted_core_frontends() -> None:
    names = frontends.names()
    assert names == tuple(sorted(names))
    assert {"pi", "claude-code", "codex"} <= set(names)


def test_install_path_and_formats() -> None:
    assert frontends.install_path("pi", InstallKind.SKILLS) == ".pi/agent/skills"
    assert FileFormat.MARKDOWN in frontends.formats("pi")


def test_unknown_frontend_raises() -> None:
    try:
        frontends.get("nope")
    except KeyError:
        return
    raise AssertionError("expected KeyError")


def test_overlay_wins() -> None:
    class Custom(frontends.get("pi")):  # type: ignore[misc]
        install_paths: ClassVar[Mapping[InstallKind, str]] = {
            InstallKind.RULES: ".custom",
        }

    loaded = frontends.load(discover=lambda: (Custom,))
    assert loaded["pi"].install_paths[InstallKind.RULES] == ".custom"
    assert issubclass(loaded["pi"], Frontend)
