"""Tests for the core issue tracker loader."""

from __future__ import annotations

import fai_core
from fai_core import IssueTracker
import pytest

from llm_prompts.issue_trackers import trackers


def test_names_are_sorted_core_issue_trackers() -> None:
    names = trackers.names()
    assert names
    assert names == tuple(sorted(names))
    core = {d.name for d in fai_core.discover() if issubclass(d, IssueTracker)}
    assert set(names) == core


def test_get_returns_the_class() -> None:
    name = trackers.names()[0]
    assert issubclass(trackers.get(name), IssueTracker)


def test_unknown_name_raises_listing_known_names() -> None:
    with pytest.raises(KeyError, match="no-such-tracker") as info:
        trackers.get("no-such-tracker")
    assert trackers.names()[0] in str(info.value)


def test_registered_overlay_is_used_without_edit() -> None:
    class Extra(IssueTracker):
        name = "extra-tracker"

    loaded = trackers.load(discover=lambda: (Extra,))
    assert loaded == {"extra-tracker": Extra}


def test_load_skips_other_kinds() -> None:
    assert trackers.load(discover=lambda: (fai_core.Frontend,)) == {}
