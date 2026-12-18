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
