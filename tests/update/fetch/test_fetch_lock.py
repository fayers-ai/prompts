"""Tests for the update check fetch: narrow, one at a time, ref race recovery."""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING

import pytest
from support.git_repo import git, tagged_remote

from llm_prompts.commands.update_messages import _local_source_messages
from llm_prompts.git.fetch.lock import fetch_lock
from llm_prompts.git.main_sync import run_git

if TYPE_CHECKING:
    from pathlib import Path

    from conftest import FakeSubprocess

_RACE = "error: cannot lock ref 'refs/remotes/origin/main': is at X but expected Y"


def test_the_update_check_fetches_only_the_tracked_branch_and_release_tags(
    tmp_path: Path, fake_subprocess: FakeSubprocess
) -> None:
    clone = tmp_path / "clone"
    (clone / ".git").mkdir(parents=True)
    fake_subprocess.on("rev-parse", "--abbrev-ref", stdout="origin/main\n")

    _local_source_messages("core", str(clone))

    [fetch] = fake_subprocess.matching("fetch")
    assert "--tags" not in fetch
    assert fetch[-3:] == [
        "origin",
        "+refs/heads/main:refs/remotes/origin/main",
        "+refs/tags/v*:refs/tags/v*",
    ]


def test_a_fetch_that_loses_a_ref_race_prunes_origin_and_retries_once(
    tmp_path: Path, fake_subprocess: FakeSubprocess
) -> None:
    clone = tmp_path / "clone"
    (clone / ".git").mkdir(parents=True)
    fake_subprocess.on("fetch", returncode=[1, 0], stderr=[_RACE, ""])

    result = run_git(clone, "fetch", "--quiet")

    assert result.returncode == 0
    assert len(fake_subprocess.matching("fetch")) == 2
    assert len(fake_subprocess.matching("remote", "prune", "origin")) == 1


def test_a_fetch_that_keeps_failing_on_a_ref_race_retries_only_once(
    tmp_path: Path, fake_subprocess: FakeSubprocess
) -> None:
    clone = tmp_path / "clone"
    (clone / ".git").mkdir(parents=True)
    fake_subprocess.on("fetch", returncode=1, stderr="would clobber existing tag")

    result = run_git(clone, "fetch", "--quiet")

    assert result.returncode == 1
    assert len(fake_subprocess.matching("fetch")) == 2


@pytest.mark.real_io
def test_a_fetch_waits_while_another_fetch_of_the_repository_runs(
    tmp_path: Path,
) -> None:
    remote = tagged_remote(tmp_path)
    clone = tmp_path / "clone"
    clone.mkdir()
    git(clone, "init", "-q", "-b", "main")
    git(clone, "remote", "add", "origin", str(remote))
    finished = threading.Event()

    def fetch() -> None:
        run_git(clone, "fetch", "--quiet")
        finished.set()

    with fetch_lock(clone, 5):
        thread = threading.Thread(target=fetch)
        thread.start()
        time.sleep(0.5)
        assert not finished.is_set()
    thread.join(timeout=30)

    assert finished.is_set()
    assert git(clone, "tag", "--list") == "v0.1.0"
