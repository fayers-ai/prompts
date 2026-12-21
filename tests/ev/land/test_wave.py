"""Tests for the eagle-vision scout runner command."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import TYPE_CHECKING

from conftest import skill_script_path
import pytest

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.real_io

_FOCUS = skill_script_path("eagle-vision", "focus.py")


def test_scripts_copies_the_children_into_the_ev_dir(tmp_path: Path) -> None:
    """The scripts command copies both children, ignores them and prints the dir."""
    plan = tmp_path.resolve() / "plan"
    plan.mkdir()
    for _ in range(2):
        done = subprocess.run(
            [sys.executable, str(_FOCUS), "scripts", str(plan)],
            check=True,
            capture_output=True,
            text=True,
        )
        assert done.stdout.strip() == str(plan / ".ev")
    skill = _FOCUS.parent
    for source, name in (
        ("build-wave.js", "build-wave.js"),
        ("flows/land-wave.js", "land-wave.js"),
    ):
        assert (plan / ".ev" / name).read_bytes() == (skill / source).read_bytes()
    assert (plan / ".ev" / ".gitignore").read_text(encoding="utf-8").strip() == "*"


def _focus(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(_FOCUS), *args],
        check=check,
        capture_output=True,
        text=True,
    )


def _plan(tmp_path: Path, test: str, *, lead: bool = True) -> Path:
    plan = tmp_path.resolve() / "plan"
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")
    }
    subprocess.run(
        [str(shutil.which("git")), "init", "-q", str(tmp_path.resolve())],
        check=True,
        env=env,
    )
    _focus("init", str(plan))
    _focus("add", str(plan), "alpha")
    _focus("set-test", str(plan), "alpha", test)
    if lead:
        node = plan / "nodes" / "alpha.md"
        node.write_text(node.read_text().replace("---\n", "---\nlead: x\n", 1))
    return plan


def test_scout_prints_pre_fail_when_the_upstream_sync_conflicts(tmp_path: Path) -> None:
    """A conflict in a repo's upstream sync stops the wave before any node runs."""
    plan = tmp_path.resolve() / "plan"
    for args in (["init"], ["add", "alpha"]):
        subprocess.run(
            [sys.executable, str(_FOCUS), args[0], str(plan), *args[1:]],
            check=True,
            capture_output=True,
        )
    (plan / "build.sh").write_text(
        'ev_upstream_sync() { echo "CONFLICT in $1"; return 1; }\n'
    )
    scout = subprocess.run(
        [
            sys.executable,
            str(_FOCUS),
            "scout",
            str(plan),
            "--wave",
            "1",
            "--stamp",
            "t",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert "PRE_FAIL . " in scout.stdout
    assert "NODE alpha notready todo" in scout.stdout
    assert scout.stdout.splitlines()[-1] == "SCOUT_END"


def test_lead_marks_a_node_done_when_its_check_passes(tmp_path: Path) -> None:
    """A lead node whose check passes becomes done."""
    plan = _plan(tmp_path, "true")
    lead = _focus("lead", str(plan), "alpha", "--stamp", "t")
    assert "LEAD_DONE alpha" in lead.stdout
    assert (plan / "nodes" / "done" / "alpha.md").is_file()


def test_lead_runs_its_check_in_the_repo_of_its_plan_dir(tmp_path: Path) -> None:
    """A lead node's test command runs in the repo, not the runner's folder."""
    plan = _plan(tmp_path, "test -f repo-marker")
    (tmp_path / "repo-marker").write_text("")
    lead = _focus("lead", str(plan), "alpha", "--stamp", "t")
    assert "LEAD_DONE alpha" in lead.stdout


def test_scout_skips_the_preflight_of_a_done_lead_node(tmp_path: Path) -> None:
    """A done lead node of an earlier wave has no commit to check for."""
    plan = _plan(tmp_path, "true")
    _focus("add", str(plan), "beta", "--depends", "alpha")
    _focus("lead", str(plan), "alpha", "--stamp", "t")
    scout = _focus("scout", str(plan), "--wave", "2", "--stamp", "t")
    assert "PRE_" not in scout.stdout
    assert "NODE beta notready todo" in scout.stdout


def test_lead_prints_lead_due_when_its_check_fails(tmp_path: Path) -> None:
    """A lead node whose check fails stays to do."""
    plan = _plan(tmp_path, "false")
    lead = _focus("lead", str(plan), "alpha", "--stamp", "t")
    assert "LEAD_DUE alpha ." in lead.stdout
    assert (plan / "nodes" / "alpha.md").is_file()


def test_lead_rejects_a_node_without_lead(tmp_path: Path) -> None:
    """A node with no lead key is not a lead node."""
    plan = _plan(tmp_path, "true", lead=False)
    lead = _focus("lead", str(plan), "alpha", "--stamp", "t", check=False)
    assert lead.returncode == 1
    assert "'alpha' is not a lead node" in lead.stderr


def test_lead_run_calls_ev_lead_with_the_id_and_dir(tmp_path: Path) -> None:
    """With --run the ev_lead hook gets the node id and plan dir."""
    plan = _plan(tmp_path, "true")
    seen = tmp_path / "seen"
    body = f'echo "$1 $2" > {seen}; return 4'
    (plan / "build.sh").write_text(f"ev_lead() {{ {body}; }}\n")
    lead = _focus("lead", str(plan), "alpha", "--stamp", "t", "--run")
    assert seen.read_text() == "alpha .\n"
    assert "LEAD_FAIL alpha 4" in lead.stdout
    assert (plan / "nodes" / "alpha.md").is_file()
