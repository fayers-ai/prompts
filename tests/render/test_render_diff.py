"""Tests for the render-diff fixture."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

import pytest

from llm_prompts import frontends

if TYPE_CHECKING:
    from pathlib import Path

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


def test_one_sided_file_is_reported_with_every_line_added_or_removed() -> None:
    from render import render_diff

    key = (frontends.names()[0], "only/here.md")
    added = render_diff.diff_trees({}, {key: "one\ntwo\n"})
    removed = render_diff.diff_trees({key: "one\ntwo\n"}, {})
    assert "+one" in added[key]
    assert "+two" in added[key]
    assert "-one" in removed[key]
    assert "-two" in removed[key]


def test_none_ref_renders_an_uncommitted_prompt_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from render import render_diff

    copy = tmp_path / "copy"
    render_diff._checkout(_REF, copy)
    rule = copy / "src/llm_prompts/prompts/shared/rules/marker.md"
    marker = "an uncommitted edit marker line"
    rule.parent.mkdir(parents=True, exist_ok=True)
    rule.write_text(f"# Marker\n\n{marker}\n")
    monkeypatch.setattr(render_diff, "_REPO", copy)
    tree = render_diff.render_tree(None)
    assert any(marker in text for text in tree.values())


def test_ref_install_runs_in_the_checkouts_locked_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from render import render_diff

    commands: list[list[str]] = []
    real_run = subprocess.run

    def record(
        command: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        commands.append([str(part) for part in command])
        return real_run(command, **kwargs)  # type: ignore[call-overload, no-any-return]

    monkeypatch.setattr(subprocess, "run", record)
    render_diff.render_tree(_REF)
    installs = [c for c in commands if "install" in c and "--no-update" in c]
    assert installs
    for command in installs:
        assert "--frozen" in command
        project = command[command.index("--project") + 1]
        assert project != str(render_diff._REPO)
