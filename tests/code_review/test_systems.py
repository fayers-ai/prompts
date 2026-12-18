"""Tests for the core code review system loader."""

from __future__ import annotations

import fai_core
from fai_core import CodeReview
import pytest

from llm_prompts.code_review import systems as review_systems


def test_names_are_sorted_core_code_review_systems() -> None:
    names = review_systems.names()
    assert names
    assert names == tuple(sorted(names))
    core = {d.name for d in fai_core.discover() if issubclass(d, CodeReview)}
    assert set(names) == core


def test_get_returns_the_class() -> None:
    name = review_systems.names()[0]
    assert issubclass(review_systems.get(name), CodeReview)


def test_unknown_name_raises() -> None:
    with pytest.raises(KeyError, match="no-such-review"):
        review_systems.get("no-such-review")


def test_registered_overlay_is_used_without_edit() -> None:
    class Extra(CodeReview):
        name = "extra-review"

    loaded = review_systems.load(discover=lambda: (Extra,))
    assert loaded == {"extra-review": Extra}


def test_load_skips_other_kinds() -> None:
    assert review_systems.load(discover=lambda: (fai_core.Frontend,)) == {}
