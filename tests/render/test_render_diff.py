"""Tests for the render-diff fixture."""

from __future__ import annotations

import pytest

from llm_prompts import frontends

pytestmark = pytest.mark.real_io

_REF = "HEAD"


@pytest.fixture(scope="module")
def head_tree() -> dict[tuple[str, str], str]:
    from render import render_diff

    return render_diff.render_tree(_REF)


def test_render_tree_covers_every_frontend(
    head_tree: dict[tuple[str, str], str],
) -> None:
    assert {frontend for frontend, _ in head_tree} == set(frontends.names())


def test_one_changed_file_is_the_only_pair_reported(
    head_tree: dict[tuple[str, str], str],
) -> None:
    from render import render_diff

    key = next(k for k, text in sorted(head_tree.items()) if text.strip())
    changed = dict(head_tree)
    changed[key] = head_tree[key].rstrip("\n") + "\nan added line\n"
    result = render_diff.diff_trees(head_tree, changed)
    assert list(result) == [key]
    assert "+an added line" in result[key]
