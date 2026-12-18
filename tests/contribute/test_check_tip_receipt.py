"""Tests that check_tip skips `just` and installs for a tip with a passing receipt."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from support.git_repo import git

from llm_prompts.github.contribute.prs import check_tip
from llm_prompts.guards.commit.gate_run import _run_fingerprint, _run_key
from llm_prompts.guards.receipts import ReceiptStore

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return a repo whose `just` appends its arguments to `ran`."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    just = bin_dir / "just"
    just.write_text(f'#!/bin/sh\necho "$@" >> {tmp_path}/ran\n', encoding="utf-8")
    just.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    (root := tmp_path / "repo").mkdir()
    (root / "justfile").write_text("default:\n", encoding="utf-8")
    for args in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-qm", "x")):
        git(root, *args)
    return root


def _ran(repo: Path) -> list[str]:
    ran = repo.parent / "ran"
    return ran.read_text(encoding="utf-8").splitlines() if ran.exists() else []


@pytest.mark.real_io
def test_fresh_receipt_skips_just(repo: Path) -> None:
    ReceiptStore().record(
        repo, _run_fingerprint(repo), _run_key(repo, str(repo), ["just"])
    )
    assert check_tip(repo, "HEAD", "main") is None
    assert "" not in _ran(repo)


@pytest.mark.real_io
def test_changed_tip_runs_just(repo: Path) -> None:
    ReceiptStore().record(
        repo, _run_fingerprint(repo), _run_key(repo, str(repo), ["just"])
    )
    (repo / "new.txt").write_text("x", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "y")
    assert check_tip(repo, "HEAD", "main") is None
    assert "" in _ran(repo)


@pytest.mark.real_io
def test_fresh_receipt_skips_installs(repo: Path) -> None:
    uv = repo.parent / "bin" / "uv"
    uv.write_text(f'#!/bin/sh\necho "uv $@" >> {repo.parent}/ran\n', encoding="utf-8")
    uv.chmod(0o755)
    (repo / "uv.lock").write_text("", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "lock")
    ReceiptStore().record(
        repo, _run_fingerprint(repo), _run_key(repo, str(repo), ["just"])
    )
    assert check_tip(repo, "HEAD", "main") is None
    assert not any(line.startswith("uv sync") for line in _ran(repo))
