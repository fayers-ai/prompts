"""Tests for the per-repo code-quality scope."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from llm_prompts.guards.quality_limits import limit_findings
from llm_prompts.guards.quality_ruff import ruff_findings
from llm_prompts.guards.quality_scope import SINCE_FILE, quality_paths
from llm_prompts.home import state_dir

pytestmark = pytest.mark.real_io

SINCE = 1_700_000_000


def _on(path: str | Path) -> bool:
    return bool(quality_paths(Path(path), [""]))


def _git(cwd: Path, *args: str, date: int = SINCE) -> None:
    env = {**os.environ, "GIT_COMMITTER_DATE": f"{date} +0000"}
    subprocess.run(["git", "-C", str(cwd), *args], check=True, env=env)


def _repo(path: Path, date: int | None = None, remote: str = "") -> Path:
    path.mkdir()
    _git(path, "init", "-q")
    if remote:
        _git(path, "remote", "add", "origin", remote)
    if date is not None:
        _git(
            path,
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "root",
            date=date,
        )
    return path


def _config(isolated_config_dir: Path, text: str, since: int = SINCE) -> None:
    (isolated_config_dir / "config.toml").write_text(text, encoding="utf-8")
    marker = state_dir(SINCE_FILE)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(str(since), encoding="utf-8")


def test_disabled_is_off_everywhere(isolated_config_dir: Path, tmp_path: Path) -> None:
    _config(isolated_config_dir, '[quality.repos]\n"o/r" = true\n')
    repo = _repo(tmp_path / "r", SINCE + 10, "https://github.com/o/r.git")

    assert not _on(repo)


@pytest.mark.parametrize(("listed", "date"), [(True, SINCE - 10), (False, SINCE + 10)])
def test_listed_repo_overrides_the_date(
    isolated_config_dir: Path, tmp_path: Path, listed: bool, date: int
) -> None:
    _config(
        isolated_config_dir,
        f'[quality]\nenabled = true\n[quality.repos]\n"o/r" = {str(listed).lower()}\n',
    )
    repo = _repo(tmp_path / "r", date, "git@github.com:O/R.git")

    assert _on(repo) is listed


def test_listed_repo_matches_the_upstream_remote(
    isolated_config_dir: Path, tmp_path: Path
) -> None:
    _config(
        isolated_config_dir,
        '[quality]\nenabled = true\n[quality.repos]\n"o/r" = true\n',
    )
    repo = _repo(tmp_path / "r", SINCE - 10, "https://github.com/fork/r.git")
    _git(repo, "remote", "add", "upstream", "https://github.com/o/r.git")
    _git(repo, "remote", "set-url", "origin", "https://github.com/fork/r.git")

    assert _on(repo)


def test_shallow_clone_is_off(isolated_config_dir: Path, tmp_path: Path) -> None:
    _config(isolated_config_dir, "[quality]\nenabled = true\n")
    source = _repo(tmp_path / "source", SINCE + 10)
    clone = tmp_path / "clone"
    subprocess.run(
        ["git", "clone", "-q", "--depth", "1", source.as_uri(), str(clone)],
        check=True,
    )

    assert not _on(clone)


def test_not_a_git_repo_is_off(isolated_config_dir: Path, tmp_path: Path) -> None:
    _config(isolated_config_dir, "[quality]\nenabled = true\n")

    assert not _on(tmp_path)


@pytest.mark.parametrize(
    ("date", "expected"), [(SINCE - 10, False), (SINCE + 10, True)]
)
def test_root_commit_time_against_the_marker(
    isolated_config_dir: Path, tmp_path: Path, date: int, expected: bool
) -> None:
    _config(isolated_config_dir, "[quality]\nenabled = true\n")

    assert _on(_repo(tmp_path / "r", date)) is expected


def test_empty_repo_is_on(isolated_config_dir: Path, tmp_path: Path) -> None:
    _config(isolated_config_dir, "[quality]\nenabled = true\n")

    assert _on(_repo(tmp_path / "r"))


def test_marker_is_written_once(isolated_config_dir: Path, tmp_path: Path) -> None:
    (isolated_config_dir / "config.toml").write_text(
        "[quality]\nenabled = true\n", encoding="utf-8"
    )
    repo = _repo(tmp_path / "r")
    marker = state_dir(SINCE_FILE)

    _on(repo)
    first = marker.read_text(encoding="utf-8")
    marker.write_text("5", encoding="utf-8")
    _on(repo)

    assert first.isdigit()
    assert marker.read_text(encoding="utf-8") == "5"


def test_a_project_key_overrides_a_listed_repo(
    isolated_config_dir: Path, tmp_path: Path
) -> None:
    repo = _repo(tmp_path / "r", SINCE + 10, "https://github.com/o/r.git")
    _config(
        isolated_config_dir,
        f'[quality]\nenabled = true\n[quality.repos]\n"o/r" = true\n'
        f'[projects."{repo}".quality]\nenabled = false\n',
    )

    assert not _on(repo)


def test_a_project_key_sets_quality_for_the_files_under_it_only(
    isolated_config_dir: Path, tmp_path: Path
) -> None:
    repo = _repo(tmp_path / "r")
    (repo / "ruff.toml").write_text("[lint]\nselect = []\n", encoding="utf-8")
    (isolated_config_dir / "config.toml").write_text(
        f'[projects."{repo / "strict"}".quality]\n'
        "enabled = true\nmax_file_lines = 2\nmax_complexity = 1\n",
        encoding="utf-8",
    )
    complex_code = "def f(a):\n    if a:\n        return 1\n    return 2\n"
    for folder in ("strict", "loose"):
        (repo / folder).mkdir()
        (repo / folder / "a.py").write_text(complex_code, encoding="utf-8")

    assert [f for f in limit_findings(repo) if "file has" in f] == [
        "strict/a.py: file has 4 lines, over the limit of 2, and is new"
    ]
    assert [line.split(":")[0] for line in ruff_findings(repo) if "C901" in line] == [
        "strict/a.py"
    ]


def test_a_run_with_no_files_still_starts_the_cutoff(
    isolated_config_dir: Path, tmp_path: Path
) -> None:
    (isolated_config_dir / "config.toml").write_text(
        "[quality]\nenabled = true\n", encoding="utf-8"
    )

    quality_paths(_repo(tmp_path / "r", SINCE), [])

    assert state_dir(SINCE_FILE).exists()
