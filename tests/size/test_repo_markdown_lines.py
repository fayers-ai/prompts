"""The long-line check covers every markdown file of the repo."""

from __future__ import annotations

import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

from llm_prompts.size.guard import CHECKED_TARGETS, check
from llm_prompts.size.limits import MAX_LINE_CHARS, NO_LONG_LINES

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.real_io


def _repo(tmp_path: Path) -> Path:
    subprocess.run(
        [shutil.which("git") or "git", "init", "-q", str(tmp_path)], check=True
    )
    prompts = tmp_path / "src" / "pkg" / "prompts"
    prompts.mkdir(parents=True)
    return prompts


def _track(root: Path) -> None:
    subprocess.run(
        [shutil.which("git") or "git", "-C", str(root), "add", "-A"], check=True
    )


def _failed(prompts: Path, repo_markdown: bool = True) -> set[str]:
    result = check([prompts], targets=CHECKED_TARGETS[:1], repo_markdown=repo_markdown)
    return {v.dest_name for v in result.violations if v.metric == NO_LONG_LINES}


def test_long_line_in_docs_markdown_fails(tmp_path: Path) -> None:
    prompts = _repo(tmp_path)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "long.md").write_text("x" * (MAX_LINE_CHARS + 1) + "\n")
    (tmp_path / "docs" / "short.md").write_text("Short line.\n")
    (tmp_path / "CHANGELOG.md").write_text("x" * (MAX_LINE_CHARS + 1) + "\n")

    _track(tmp_path)
    assert _failed(prompts) == {"docs/long.md"}


def test_synced_github_directory_is_skipped(tmp_path: Path) -> None:
    prompts = _repo(tmp_path)
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "AGENTS.shared.md").write_text("x" * (MAX_LINE_CHARS + 1))
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / ".github").mkdir()
    (tmp_path / "docs" / ".github" / "long.md").write_text("x" * (MAX_LINE_CHARS + 1))

    _track(tmp_path)
    assert _failed(prompts) == {"docs/.github/long.md"}


def test_only_the_checked_roots_checkout_is_scanned(tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(
        [shutil.which("git") or "git", "init", "-q", str(tmp_path)], check=True
    )
    (tmp_path / "outer.md").write_text("x" * (MAX_LINE_CHARS + 1))
    _track(tmp_path)
    prompts = _repo(other)
    (other / "docs").mkdir()
    (other / "docs" / "long.md").write_text("x" * (MAX_LINE_CHARS + 1))

    _track(other)
    assert _failed(prompts) == {"docs/long.md"}


def test_repo_markdown_is_ignored_unless_asked(tmp_path: Path) -> None:
    prompts = _repo(tmp_path)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "long.md").write_text("x" * (MAX_LINE_CHARS + 1))

    _track(tmp_path)
    assert _failed(prompts, repo_markdown=False) == set()
    assert _failed(prompts) == {"docs/long.md"}


def test_an_overlay_roots_checkout_is_not_scanned(tmp_path: Path) -> None:
    (tmp_path / "core").mkdir()
    (tmp_path / "overlay").mkdir()
    prompts = _repo(tmp_path / "core")
    overlay = _repo(tmp_path / "overlay")
    (tmp_path / "overlay" / "README.md").write_text("x" * (MAX_LINE_CHARS + 1))

    _track(tmp_path / "overlay")
    result = check([prompts, overlay], targets=CHECKED_TARGETS[:1], repo_markdown=True)

    assert not {v.dest_name for v in result.violations if v.metric == NO_LONG_LINES}


def test_untracked_and_ignored_markdown_is_not_checked(tmp_path: Path) -> None:
    prompts = _repo(tmp_path)
    long = "x" * (MAX_LINE_CHARS + 1)
    (tmp_path / ".gitignore").write_text("scratch/\n")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "tracked.md").write_text(long)
    _track(tmp_path)
    (tmp_path / "HANDOFF.md").write_text(long)
    (tmp_path / "scratch").mkdir()
    (tmp_path / "scratch" / "notes.md").write_text(long)

    assert _failed(prompts) == {"docs/tracked.md"}
