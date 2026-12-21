from __future__ import annotations

import shutil
import subprocess
from typing import TYPE_CHECKING

from affected import ALL, changed_files, merge_base, select, touches
import pytest

if TYPE_CHECKING:
    from pathlib import Path

GIT = shutil.which("git") or "git"


def _write(root: Path, name: str, text: str = "") -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_a_prompt_change_selects_the_tests_that_name_it_or_check_prompts(
    tmp_path: Path,
) -> None:
    _write(tmp_path, "tests/test_reads.py", "real_prompts 'git-rule'\n")
    _write(tmp_path, "tests/test_any_prompt.py", "real_prompts\n")
    _write(tmp_path, "tests/test_prose.py", "the git-rule text\n")
    _write(tmp_path, "tests/test_prompt_sizes.py")
    _write(tmp_path, "tests/test_other.py", "def test_x(): ...\n")
    changed = ["src/llm_prompts/prompts/shared/rules/git-rule.md"]
    assert select(tmp_path, "python", changed) == [
        "tests/test_prompt_sizes.py",
        "tests/test_reads.py",
    ]


def test_a_markdown_change_outside_src_selects_the_size_check(
    tmp_path: Path,
) -> None:
    _write(tmp_path, "tests/size/test_repo_markdown_lines.py")
    _write(tmp_path, "tests/test_other.py", "def test_x(): ...\n")
    assert select(tmp_path, "python", ["docs/pi.md"]) == [
        "tests/size/test_repo_markdown_lines.py"
    ]


def test_a_data_file_selects_the_tests_that_name_it(tmp_path: Path) -> None:
    _write(tmp_path, "tests/test_bench.py", "scenarios dir\n")
    _write(tmp_path, "tests/test_other.py", "")
    changed = ["src/llm_prompts/benchmark/scenarios/x.toml"]
    assert select(tmp_path, "python", changed) == ["tests/test_bench.py"]


def test_a_ts_change_leaves_the_pick_to_vitest_unless_it_runs_everything(
    tmp_path: Path,
) -> None:
    assert select(tmp_path, "ts", ["src/dep.js"]) == ["CHANGED"]
    assert select(tmp_path, "ts", ["vitest.config.ts"]) == [ALL]


def test_a_shared_test_helper_or_config_change_runs_everything(
    tmp_path: Path,
) -> None:
    for name in (
        "tests/conftest.py",
        "pyproject.toml",
        "justfile",
        "tests/ts/clean-env.ts",
    ):
        assert select(tmp_path, "python", [name]) == [ALL]


def test_static_checks_run_only_for_the_kinds_of_file_that_changed() -> None:
    assert touches(["src/a.py"], "py")
    assert not touches(["src/a.py"], "ts")
    assert touches(["x/a.ts"], "ts")
    assert not touches(["x/a.md"], "py")
    assert touches(["pyproject.toml"], "ts")


@pytest.mark.real_io
def test_a_branch_without_an_upstream_counts_its_commits_since_the_default_branch(
    tmp_path: Path,
) -> None:
    def git(*args: str) -> None:
        subprocess.run(
            [GIT, "-c", "user.name=t", "-c", "user.email=t@t", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    git("init", "-b", "main")
    git("config", "init.defaultBranch", "main")
    _write(tmp_path, "base.txt")
    git("add", ".")
    git("commit", "-m", "base")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("switch", "-c", "feature")
    _write(tmp_path, "src/changed.py")
    git("add", ".")
    git("commit", "-m", "change")
    assert changed_files(tmp_path) == ["src/changed.py"]


@pytest.mark.real_io
def test_a_pushed_branch_is_compared_with_the_default_branch_not_its_own_upstream(
    tmp_path: Path,
) -> None:
    def git(*args: str) -> str:
        return subprocess.run(
            [GIT, "-c", "user.name=t", "-c", "user.email=t@t", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    git("init", "-b", "main")
    git("config", "init.defaultBranch", "main")
    _write(tmp_path, "base.txt")
    git("add", ".")
    git("commit", "-m", "base")
    base = git("rev-parse", "HEAD")
    git("update-ref", "refs/remotes/origin/main", base)
    git("switch", "-c", "feature")
    _write(tmp_path, "src/changed.ts")
    git("add", ".")
    git("commit", "-m", "change")
    git("update-ref", "refs/remotes/origin/feature", "HEAD")
    git("config", "branch.feature.remote", "origin")
    git("config", "branch.feature.merge", "refs/heads/feature")
    assert merge_base(tmp_path) == base


@pytest.mark.real_io
def test_an_explicit_base_or_a_merge_commit_head_gives_the_base_without_origin_refs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def git(*args: str) -> str:
        return subprocess.run(
            [GIT, "-c", "user.name=t", "-c", "user.email=t@t", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    git("init", "-b", "main")
    _write(tmp_path, "base.txt")
    git("add", ".")
    git("commit", "-m", "base")
    base = git("rev-parse", "HEAD")
    git("switch", "-c", "feature")
    _write(tmp_path, "src/changed.py")
    git("add", ".")
    git("commit", "-m", "change")
    git("switch", "main")
    git("merge", "--no-ff", "-m", "merge", "feature")
    monkeypatch.delenv("AFFECTED_BASE", raising=False)
    assert merge_base(tmp_path) == base
    assert changed_files(tmp_path) == ["src/changed.py"]
    monkeypatch.setenv("AFFECTED_BASE", "HEAD")
    assert merge_base(tmp_path) == "HEAD"
