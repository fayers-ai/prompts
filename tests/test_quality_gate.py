"""Tests for the push block of the code-quality agent gate."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from llm_prompts.guards import quality_gate
from llm_prompts.guards.quality_gate import quality_block
from llm_prompts.guards.quality_scope import SINCE_FILE
from llm_prompts.guards.receipts import push_order
from llm_prompts.home import state_dir

pytestmark = pytest.mark.real_io


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@e.com",
            *args,
        ],
        check=True,
    )


def _repo_with_a_committed_finding(path: Path, origin_head: bool = True) -> Path:
    path.mkdir()
    _git(path, "init", "-q")
    _git(path, "config", "init.defaultBranch", "main")
    (path / "ruff.toml").write_text('[lint]\nselect = ["F401"]\n', encoding="utf-8")
    _git(path, "add", "-A")
    _git(path, "commit", "-qm", "base")
    _git(path, "update-ref", "refs/remotes/origin/main", "HEAD")
    if origin_head:
        _git(
            path, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"
        )
    (path / "a.py").write_text("import os\n", encoding="utf-8")
    _git(path, "add", "-A")
    _git(path, "commit", "-qm", "add")
    return path


@pytest.mark.parametrize(("agent_gate", "blocked"), [("true", True), ("false", False)])
def test_a_push_is_blocked_only_while_the_agent_gate_finds_a_problem(
    isolated_config_dir: Path, tmp_path: Path, agent_gate: str, blocked: bool
) -> None:
    (isolated_config_dir / "config.toml").write_text(
        f"[quality]\nenabled = true\nagent_gate = {agent_gate}\n", encoding="utf-8"
    )
    marker = state_dir(SINCE_FILE)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("0", encoding="utf-8")
    repo = _repo_with_a_committed_finding(tmp_path / "r")

    message = quality_block(repo, "`make check`")

    assert (message is not None and "a.py" in message) is blocked
    assert (message is not None and push_order("`make check`") in message) is blocked


def test_a_committed_finding_blocks_a_push_where_origin_head_is_unset(
    isolated_config_dir: Path, tmp_path: Path
) -> None:
    (isolated_config_dir / "config.toml").write_text(
        "[quality]\nenabled = true\nagent_gate = true\n", encoding="utf-8"
    )
    marker = state_dir(SINCE_FILE)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("0", encoding="utf-8")
    repo = _repo_with_a_committed_finding(tmp_path / "r", origin_head=False)

    message = quality_block(repo, "`make check`")

    assert message is not None
    assert "a.py" in message


def _counted(runs: list[int]) -> list[str]:
    runs.append(1)
    return ["finding"]


def test_an_unchanged_tree_reuses_the_findings_and_a_changed_one_recomputes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    (repo / "a.py").write_text("x = 1\n")
    runs: list[int] = []
    monkeypatch.setattr(quality_gate, "_compute", lambda *_args: _counted(runs))
    assert quality_gate.all_findings(repo) == ["finding"]
    assert quality_gate.all_findings(repo) == ["finding"]
    assert len(runs) == 1
    (repo / "a.py").write_text("x = 2\n")
    quality_gate.all_findings(repo)
    assert len(runs) == 2


def test_a_moved_head_with_the_same_files_recomputes_the_findings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q"], check=True)
    (repo / "a.py").write_text("x = 1\n")
    subprocess.run([*git, "add", "a.py"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "one"], check=True)
    runs: list[int] = []
    monkeypatch.setattr(quality_gate, "_compute", lambda *_args: _counted(runs))
    quality_gate.all_findings(repo, base="HEAD")
    quality_gate.all_findings(repo, base="HEAD")
    assert len(runs) == 1
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "two"], check=True)
    quality_gate.all_findings(repo, base="HEAD")
    quality_gate.all_findings(repo, base="HEAD")
    assert len(runs) == 2


def test_an_uncached_run_always_recomputes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    (repo / "a.py").write_text("x = 1\n")
    runs: list[int] = []
    monkeypatch.setattr(quality_gate, "_compute", lambda *_args: _counted(runs))
    quality_gate.all_findings(repo, cached=False)
    quality_gate.all_findings(repo, cached=False)
    assert len(runs) == 2
