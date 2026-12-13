"""Tests for the core frontend loader."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

import fai_core
from fai_core import FileFormat, Frontend, InstallKind
import pytest

from llm_prompts import frontends

if TYPE_CHECKING:
    from collections.abc import Mapping


def _first() -> str:
    return frontends.names()[0]


def test_names_are_sorted_core_frontends() -> None:
    names = frontends.names()
    assert names
    assert names == tuple(sorted(names))
    core = {d.name for d in fai_core.discover() if issubclass(d, Frontend)}
    assert set(names) == core


def test_install_path_and_formats() -> None:
    name = _first()
    expected = frontends.get(name).install_paths[InstallKind.SKILLS]
    assert frontends.install_path(name, InstallKind.SKILLS) == expected
    assert FileFormat.MARKDOWN in frontends.formats(name)


def test_unknown_frontend_raises() -> None:
    with pytest.raises(KeyError):
        frontends.get("no-such-frontend")


def test_overlay_wins() -> None:
    name = _first()

    class Custom(frontends.get(name)):  # type: ignore[misc]
        install_paths: ClassVar[Mapping[InstallKind, str]] = {
            InstallKind.RULES: ".custom",
        }

    loaded = frontends.load(discover=lambda: (Custom,))
    assert loaded[name].install_paths[InstallKind.RULES] == ".custom"
    assert issubclass(loaded[name], Frontend)
