"""Tests for the core model loader."""

from __future__ import annotations

import fai_core
from fai_core import Model
import pytest

from llm_prompts.models import definitions as models


def test_names_are_sorted_core_models() -> None:
    names = models.names()
    assert names
    assert names == tuple(sorted(names))
    core = {d.name for d in fai_core.discover() if issubclass(d, Model)}
    assert set(names) == core


def test_get_returns_the_class() -> None:
    name = models.names()[0]
    assert issubclass(models.get(name), Model)


def test_unknown_name_raises() -> None:
    with pytest.raises(KeyError, match="no-such-model"):
        models.get("no-such-model")


def test_registered_overlay_is_used_without_edit() -> None:
    class Extra(Model):
        name = "extra-model"

    loaded = models.load(discover=lambda: (Extra,))
    assert loaded == {"extra-model": Extra}


def test_load_skips_other_kinds() -> None:
    assert models.load(discover=lambda: (fai_core.Frontend,)) == {}
