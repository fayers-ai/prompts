"""Tests for the block on gh calls that send a listed name to a github.com repo."""

from __future__ import annotations

import logging
import os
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


def _as_user(repo: Path) -> list[str]:
    return [GIT, "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@e.x"]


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
        ("gh issue comment 1 --body-file - < body.md", True),
        ("gh api repos/o/p/issues/1/comments -f body='acme-process'", True),
        ("gh api repos/o/p/issues/1/comments -F body=@body.md", True),
        ("gh -R o/p issue create --body acme-process", True),
        ("gh issue create -bacme-process", True),
        ("gh api repos/o/p/issues/1/comments -F=body=@body.md", True),
        ("gh release create v1 body.md", True),
        ("gh issue create -R corp.example/o/p --body acme-process", True),
        ("gh issue create --title t --body 'plain text'", False),
    ],
)
def test_a_listed_name_blocks_a_gh_write(
    repo: Path, isolated_config_dir: Path, command: str, *, blocked: bool
) -> None:
    block = _block(repo, command)

    if blocked:
        assert block is not None
        assert "`acme-process`" in block
        assert str(isolated_config_dir / "internal-names.txt") in block
    else:
        assert block is None


def test_a_clustered_shorthand_value_blocks(repo: Path) -> None:
    assert _block(repo, "gh issue create -xbacme-process") is not None


def test_a_file_named_before_a_label_is_read(repo: Path) -> None:
    assert _block(repo, "gh release create v1 body.md#label") is not None


def test_a_file_with_a_comma_and_a_label_is_read(repo: Path) -> None:
    (repo / "a,b.md").write_text("acme-process", encoding="utf-8")

    assert _block(repo, "gh release create v1 'a,b.md#label'") is not None


def test_a_file_named_only_as_heredoc_text_is_not_read(repo: Path) -> None:
    gh = "gh issue create --body-file - <<"

    assert _block(repo, f"{gh}EOF\nsee body.md\nEOF") is None
    assert _block(repo, f"{gh}'EOF'\n$(cat body.md)\nEOF") is None
    assert _block(repo, f"{gh}EOF\n$(cat body.md)\nEOF") is not None


def test_a_long_inline_body_does_not_crash(repo: Path) -> None:
    body = "x" * 6000

    assert _block(repo, f"gh issue create --body '{body}'") is None


def test_a_binary_file_blocks_only_with_a_name_in_it(repo: Path) -> None:
    (repo / "clean.bin").write_bytes(b"\xff\xfe\x00")
    (repo / "named.bin").write_bytes(b"\xff\x00acme-process\xfe")

    assert _block(repo, "gh pr comment 1 --body-file clean.bin") is None
    assert _block(repo, "gh pr comment 1 --body-file named.bin") is not None


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
def test_a_named_file_that_cannot_be_opened_blocks_the_call(repo: Path) -> None:
    (repo / "locked.md").write_text("ok", encoding="utf-8")
    (repo / "locked.md").chmod(0)

    block = _block(repo, "gh pr comment 1 --body-file locked.md")

    assert block is not None
    assert "locked.md" in block


def test_a_named_pipe_is_not_read(repo: Path) -> None:
    os.mkfifo(repo / "pipe.md")

    assert _block(repo, "gh pr comment 1 --body-file pipe.md --body ok") is None


def test_names_come_from_overlays_and_the_sources_file(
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


def test_a_short_source_name_is_skipped_but_a_short_listed_name_blocks(
    repo: Path, isolated_config_dir: Path
) -> None:
    (isolated_config_dir / "internal-names.txt").write_text("xyz\n", encoding="utf-8")
    (isolated_config_dir / "internal-sources.txt").write_text("abc\n", encoding="utf-8")

    assert _block(repo, "gh issue comment 1 --body 'abc'") is None
    assert _block(repo, "gh issue comment 1 --body 'xyz'") is not None


def test_an_unreadable_name_list_blocks_with_its_path(
    repo: Path, isolated_config_dir: Path
) -> None:
    names = isolated_config_dir / "internal-names.txt"
    names.write_bytes(b"\xff\xfe")

    block = _block(repo, "gh issue create --body hi")

    assert block is not None
    assert str(names) in block
