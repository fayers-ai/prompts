"""Tests for the block on gh calls that publish an internal name to a public repo."""

from __future__ import annotations

import logging
import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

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
    monkeypatch.setattr("llm_prompts.install._discover_overlay_paths", lambda **_: [])
    (isolated_config_dir / "internal-names.txt").write_text(
        "# names\n\nacme-tool\n", encoding="utf-8"
    )
    path = tmp_path / "repo"
    subprocess.run([GIT, "init", "-q", "-b", "main", str(path)], check=True)
    remote = ["remote", "add", "origin", "git@github.com:someone/project.git"]
    subprocess.run([GIT, "-C", str(path), *remote], check=True)
    return path


def _block(repo: Path, command: str) -> str | None:
    result = CommitGuard().on_hook(
        "PreShell",
        logger=logging.getLogger("test"),
        workspace_roots=[str(repo)],
        command=f"cd {repo} && {command}",
    )
    return result.block if result else None


@pytest.mark.parametrize(
    "command",
    [
        "gh issue create --title 'use ACME-TOOL' --body ok",
        "gh issue comment 3 --body 'see acme-tool'",
        "gh pr edit 3 -b 'acme-tool here'",
        "gh pr review 3 --comment -b acme-tool",
        "gh release create v1 --notes acme-tool",
        "gh api repos/o/r/issues/3/comments -f body='acme-tool'",
        "gh api -X PATCH repos/o/r/pulls/3 --raw-field body=acme-tool",
    ],
)
def test_blocks_a_listed_name_bound_for_a_public_repo(repo: Path, command: str) -> None:
    assert "acme-tool" in (_block(repo, command) or "")


def test_reads_the_body_file(repo: Path) -> None:
    (repo / "body.md").write_text("uses acme-tool\n", encoding="utf-8")
    assert _block(repo, "gh pr create --title t --body-file body.md")


def test_reads_an_at_file_field(repo: Path) -> None:
    (repo / "body.md").write_text("uses acme-tool\n", encoding="utf-8")
    assert _block(repo, "gh api repos/o/r/issues -F body=@body.md")


@pytest.mark.parametrize(
    "command",
    [
        "gh issue create --title 'use acme-tools' --body ok",
        "gh issue view 3",
        "gh api repos/o/r/issues/3",
        "gh issue create -R someone/project --title acme-tool --body x --help",
    ],
)
def test_passes_other_text_and_reads(repo: Path, command: str) -> None:
    assert _block(repo, command) is None


def test_passes_a_repo_off_github(repo: Path) -> None:
    subprocess.run(
        [
            GIT,
            "-C",
            str(repo),
            "remote",
            "set-url",
            "origin",
            "ssh://git.corp.example/p",
        ],
        check=True,
    )
    assert _block(repo, "gh issue create --title acme-tool --body x") is None
    assert _block(repo, "gh issue create -R o/r --title acme-tool --body x")


def test_reads_overlay_and_sources_lists(
    repo: Path,
    tmp_path: Path,
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    overlay = tmp_path / "overlay"
    overlay.mkdir()
    (overlay / "internal-names.txt").write_text("acme-svc\n", encoding="utf-8")
    monkeypatch.setattr(
        "llm_prompts.install._discover_overlay_paths", lambda **_: [overlay]
    )
    (isolated_config_dir / "internal-sources.txt").write_text(
        "# skills\nacme-process\n", encoding="utf-8"
    )
    assert "acme-svc" in (_block(repo, "gh issue create --title acme-svc -b x") or "")
    assert _block(repo, "gh issue create --title 'run acme-process' -b x")
