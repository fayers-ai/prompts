"""Tests for the block on gh calls that publish an internal name to a public repo."""

from __future__ import annotations

import logging
import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

from llm_prompts import install
from llm_prompts.guards.commit_guard import CommitGuard

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.real_io
GIT = shutil.which("git") or "git"


@pytest.fixture
def repo(
    tmp_path: Path, isolated_config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Return a repo whose origin is on github.com, with one listed name."""
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")
    monkeypatch.setattr(install, "_discover_overlay_paths", lambda **_: [])
    (isolated_config_dir / "internal-names.txt").write_text(
        "# names\n\nacme-process\n", encoding="utf-8"
    )
    path = tmp_path / "repo"
    subprocess.run([GIT, "init", "-q", str(path)], check=True)
    subprocess.run(
        [GIT, "-C", str(path), "remote", "add", "origin", "git@github.com:o/p.git"],
        check=True,
    )
    (path / "body.md").write_text("Run Acme-Process first.\n", encoding="utf-8")
    return path


def _block(repo: Path, command: str) -> str | None:
    result = CommitGuard().on_hook(
        "PreShell",
        logger=logging.getLogger(__name__),
        workspace_roots=[str(repo)],
        command=command,
    )
    return result.block if result else None


@pytest.mark.parametrize(
    ("command", "blocked"),
    [
        ("gh issue create --title t --body 'see acme-process'", True),
        ("gh pr comment 1 --body-file body.md", True),
        ("gh api repos/o/p/issues/1/comments -f body='acme-process'", True),
        ("gh release create v1 --notes-file body.md", True),
        ("gh issue create -R corp.example/o/p --body acme-process", False),
        ("gh api repos/o/p/issues/1/comments --method GET -f q=acme-process", False),
        ("gh issue create --title t --body 'plain text'", False),
    ],
)
def test_a_listed_name_blocks_a_gh_call_publishing_to_a_public_repo(
    repo: Path, isolated_config_dir: Path, command: str, *, blocked: bool
) -> None:
    block = _block(repo, command)

    if blocked:
        assert block is not None
        assert "`acme-process`" in block
        assert str(isolated_config_dir / "internal-names.txt") in block
        assert "first" not in block
    else:
        assert block is None


def test_names_come_from_overlays_and_the_internal_sources_file(
    repo: Path,
    isolated_config_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    overlay = tmp_path / "overlay"
    overlay.mkdir()
    (overlay / "internal-names.txt").write_text("acme-overlay\n", encoding="utf-8")
    monkeypatch.setattr(install, "_discover_overlay_paths", lambda **_: [overlay])
    sources = isolated_config_dir / "internal-sources.txt"
    sources.write_text("acme-skill\n", encoding="utf-8")

    overlay_block = _block(repo, "gh pr create --body 'uses acme-overlay'")
    sources_block = _block(repo, "gh issue comment 1 --body 'acme-skill'")

    assert overlay_block is not None
    assert str(overlay / "internal-names.txt") in overlay_block
    assert sources_block is not None
    assert str(sources) in sources_block
