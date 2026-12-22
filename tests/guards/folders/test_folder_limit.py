"""Tests for the local folder file limit check."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from llm_prompts.guards.edits.file_structure import MAX_FILES_PER_FOLDER

pytestmark = pytest.mark.real_io

GIT = shutil.which("git") or "git"
JUSTFILE = Path(__file__).parents[3] / "justfile"


def _git(repo: Path, *args: str) -> None:
    subprocess.run([GIT, "-C", str(repo), *args], check=True, capture_output=True)


def _repo(tmp_path: Path, committed: int) -> Path:
    repo = tmp_path / "r"
    (repo / "pkg").mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    for n in range(MAX_FILES_PER_FOLDER + 1):
        (repo / f"top{n}.txt").write_text("x\n", encoding="utf-8")
    for n in range(committed):
        (repo / "pkg" / f"m{n}.txt").write_text("x\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "update-ref", "refs/remotes/origin/HEAD", "HEAD")
    (repo / "pkg" / "new.txt").write_text("x\n", encoding="utf-8")
    return repo


def _run(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "llm_prompts.guards.folders.check", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )


def test_fails_naming_the_folder_and_limit_when_a_new_file_fills_it(
    tmp_path: Path,
) -> None:
    ran = _run(_repo(tmp_path, MAX_FILES_PER_FOLDER - 1))

    assert ran.returncode == 1
    assert "pkg: folder has" in ran.stdout
    assert f"limit of {MAX_FILES_PER_FOLDER}" in ran.stdout


def test_passes_when_the_folder_stays_under_the_limit(tmp_path: Path) -> None:
    assert _run(_repo(tmp_path, MAX_FILES_PER_FOLDER - 2)).returncode == 0


def test_passes_quietly_when_the_base_is_missing(tmp_path: Path) -> None:
    repo = _repo(tmp_path, MAX_FILES_PER_FOLDER - 1)
    _git(repo, "update-ref", "-d", "refs/remotes/origin/HEAD")

    ran = _run(repo)

    assert (ran.returncode, ran.stdout) == (0, "")


def test_the_static_checks_run_the_folder_limit() -> None:
    just = shutil.which("just")
    if not just:
        pytest.skip("just is not on PATH")

    ran = subprocess.run(
        [just, "--justfile", str(JUSTFILE), "--show", "_static-core"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert "folder-limit" in ran.stdout
