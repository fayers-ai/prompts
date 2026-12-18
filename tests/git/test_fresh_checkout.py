"""Keep a primary checkout of an own repo current with its remote."""

from __future__ import annotations

import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

from llm_prompts.git.fetch.fresh import behind_note, refresh

if TYPE_CHECKING:
    from pathlib import Path

GIT = shutil.which("git") or "git"
pytestmark = pytest.mark.real_io


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        [GIT, "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _commit(repo: Path, name: str) -> None:
    (repo / name).write_text(name)
    _git(repo, "add", name)
    _git(repo, "commit", "-qm", name)


def _pair(tmp_path: Path) -> tuple[Path, Path]:
    remote = tmp_path / "remote.git"
    subprocess.run([GIT, "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    seed = tmp_path / "seed"
    subprocess.run([GIT, "clone", "-q", str(remote), str(seed)], check=True)
    _git(seed, "checkout", "-qb", "main")
    _commit(seed, "a")
    _git(seed, "push", "-q", "origin", "main")
    local = tmp_path / "local"
    subprocess.run([GIT, "clone", "-q", str(remote), str(local)], check=True)
    _commit(seed, "b")
    _git(seed, "push", "-q", "origin", "main")
    return local, seed


def test_clean_checkout_fast_forwards(tmp_path: Path) -> None:
    local, _ = _pair(tmp_path)
    assert refresh(local) is None
    assert (local / "b").exists()


def test_dirty_checkout_is_reported_not_changed(tmp_path: Path) -> None:
    local, _ = _pair(tmp_path)
    (local / "a").write_text("edit")
    note = refresh(local)
    assert note is not None
    assert "1 commit behind" in note
    assert not (local / "b").exists()
    assert (local / "a").read_text() == "edit"


def test_unpushed_commits_are_reported_not_changed(tmp_path: Path) -> None:
    local, _ = _pair(tmp_path)
    _commit(local, "c")
    before = _git(local, "rev-parse", "HEAD")
    note = refresh(local)
    assert note is not None
    assert "1 commit behind" in note
    assert _git(local, "rev-parse", "HEAD") == before


def test_behind_note_reads_without_fetching(tmp_path: Path) -> None:
    local, _ = _pair(tmp_path)
    assert behind_note(local) is None
    _git(local, "fetch", "-q")
    assert "1 commit behind" in (behind_note(local) or "")


def test_startup_block_warns_about_a_behind_own_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_prompts.hooks.session.fresh_checkouts import FreshCheckoutBlock

    local, _ = _pair(tmp_path)
    (local / "a").write_text("edit")
    _git(local, "remote", "set-url", "origin", "git@git.example.com:team/tool.git")
    monkeypatch.setattr(
        "llm_prompts.hooks.session.fresh_checkouts.configured_list",
        lambda _name: ["git.example.com/team/*"],
    )
    monkeypatch.setattr("llm_prompts.git.fetch.fresh._fetch", lambda _repo: None)
    _git(
        local,
        "fetch",
        "-q",
        str(tmp_path / "remote.git"),
        "main:refs/remotes/origin/main",
    )

    (block,) = FreshCheckoutBlock().startup_blocks([str(local)])

    assert "1 commit behind" in block.body(None)


def test_startup_block_ignores_a_repo_outside_own_repos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_prompts.hooks.session.fresh_checkouts import FreshCheckoutBlock

    local, _ = _pair(tmp_path)
    monkeypatch.setattr(
        "llm_prompts.hooks.session.fresh_checkouts.configured_list", lambda _name: []
    )

    assert FreshCheckoutBlock().startup_blocks([str(local)]) == []
