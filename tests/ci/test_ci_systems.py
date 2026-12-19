"""Tests for the core CI system loader."""

from __future__ import annotations

import fai_core
from fai_core import CI
import pytest

from llm_prompts.ci import systems as ci_systems


def test_names_are_sorted_core_ci_systems() -> None:
    names = ci_systems.names()
    assert names
    assert names == tuple(sorted(names))
    core = {d.name for d in fai_core.discover() if issubclass(d, CI)}
    assert set(names) == core


def test_get_returns_the_class() -> None:
    name = ci_systems.names()[0]
    assert issubclass(ci_systems.get(name), CI)


def test_unknown_name_raises() -> None:
    with pytest.raises(KeyError, match="no-such-ci"):
        ci_systems.get("no-such-ci")


def test_registered_overlay_is_used_without_edit() -> None:
    class Extra(CI):
        name = "extra-ci"

    loaded = ci_systems.load(discover=lambda: (Extra,))
    assert loaded == {"extra-ci": Extra}


def test_load_skips_other_kinds() -> None:
    assert ci_systems.load(discover=lambda: (fai_core.Frontend,)) == {}
