"""Tests for the CI workflow layout."""

from __future__ import annotations

from pathlib import Path
import re

import yaml

WORKFLOW = Path(__file__).parent.parent.parent / ".github" / "workflows" / "ci.yml"
JUSTFILE = Path(__file__).parent.parent.parent / "justfile"


def test_uat_checks_run_as_steps_of_one_job_that_gates_test() -> None:
    jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]

    assert [name for name in jobs if name.startswith("uat-")] == []
    steps = {step.get("name"): step for step in jobs["uat"]["steps"]}
    recipes = re.findall(r"^(uat-[a-z]+)\b", JUSTFILE.read_text(), re.MULTILINE)
    assert recipes
    for recipe in recipes:
        step = steps[recipe]
        assert step["run"] == f"just {recipe}"
        assert "!cancelled()" in step["if"]
        assert "steps.setup.outcome == 'success'" in step["if"]
    assert "uat" in jobs["test"]["needs"]


def test_macos_runs_on_prs_only_for_platform_specific_files() -> None:
    root = WORKFLOW.parent.parent.parent
    upgrade_smoke = yaml.safe_load(WORKFLOW.read_text())["jobs"]["upgrade-smoke"]
    marker = "pytest.mark." + "platform_specific"
    source = re.compile(
        r"sys\.platform|platform\.system\(|os\.name ==|darwin|launchctl|launchd"
    )
    expected = {".github/workflows/ci.yml"}
    for path in (root / "tests").rglob("*.py"):
        if marker in path.read_text():
            expected.add(path.relative_to(root).as_posix())
    for path in (root / "src").rglob("*.py"):
        if source.search(path.read_text()):
            expected.add(path.relative_to(root).as_posix())

    assert set(upgrade_smoke["with"]["macos-paths"].split()) == expected


def test_vitest_runs_in_its_own_sharded_job_that_gates_test() -> None:
    jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]

    assert "test-ts" in jobs["test"]["needs"]
    job = jobs["test-ts"]
    assert job["strategy"]["matrix"]["shard"] == [1, 2, 3]
    runs = [step for step in job["steps"] if "run" in step]
    assert [step["run"] for step in runs] == ["just test-ts 2"]
    assert runs[0]["env"]["TEST_SHARD"] == (
        "${{ matrix.shard }}/${{ strategy.job-total }}"
    )
    (line,) = re.findall(r"^ci-checks:.*$", JUSTFILE.read_text(), re.MULTILINE)
    assert "test-ts" not in line
    assert "_checks" not in line


def test_tested_tree_runs_only_in_the_merge_queue() -> None:
    jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]

    assert "github.event_name == 'merge_group'" in jobs["tested-tree"]["if"]
