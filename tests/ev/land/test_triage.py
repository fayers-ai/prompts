"""Tests for the triage command of eagle-vision focus.py."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
from typing import TYPE_CHECKING

from conftest import skill_script_path
import pytest

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = pytest.mark.real_io


def node(plan: Path, stage: str, name: str, scope: str, test: str) -> None:
    """Write a node file into a stage folder."""
    folder = plan / "nodes" / stage
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.md").write_text(
        f"---\nscope: {scope}\ntest: {test}\n---\nbody\n"
    )


def run_triage(plan: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run focus.py triage on the wave 1 logs of a plan."""
    return subprocess.run(
        [
            sys.executable,
            str(skill_script_path("eagle-vision", "focus.py")),
            "triage",
            str(plan),
            "--wave",
            "1",
            "--stamp",
            "s1",
            *args,
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def triage(plan: Path, failed: str, *args: str) -> list[str]:
    """The triage lines for a wave 1 check log holding the failed lines."""
    logs = Path(f"/tmp/eagle-vision{plan}/wave-1/s1")  # ruff: ignore[hardcoded-temp-file]
    logs.mkdir(parents=True)
    (logs / "check-wave-root.log").write_text(failed)
    return run_triage(plan, *args).stdout.splitlines()


@pytest.fixture
def plan(tmp_path: Path) -> Iterator[Path]:
    """A plan with a done node and a node in testing."""
    base = tmp_path / "plan"
    node(base, "done", "old", "src/old/", "pytest tests/test_old.py")
    node(base, "testing", "new", "src/new/", "pytest tests/test_new.py")
    yield base
    shutil.rmtree(f"/tmp/eagle-vision{base}", ignore_errors=True)  # ruff: ignore[hardcoded-temp-file]


class TestTriage:
    """Tests for classifying the failing tests of a wave's check logs."""

    def test_exits_zero_after_classifying_a_failure(self, plan: Path) -> None:
        logs = Path(f"/tmp/eagle-vision{plan}/wave-1/s1")  # ruff: ignore[hardcoded-temp-file]
        logs.mkdir(parents=True)
        (logs / "check-wave-root.log").write_text("FAILED src/new/a.py::test_a\n")
        out = run_triage(plan, "--unmerged", "new")
        assert out.returncode == 0
        assert "TRIAGE unbuilt" in out.stdout

    def test_exits_one_without_check_logs(self, plan: Path) -> None:
        out = run_triage(plan)
        assert out.returncode == 1
        assert "TRIAGE_STATE" in out.stdout

    def test_unbuilt_in_a_not_done_nodes_scope(self, plan: Path) -> None:
        lines = triage(
            plan, "FAILED src/new/a_test.py::test_a - boom\n", "--unmerged", "new"
        )
        assert lines == ["TRIAGE unbuilt . src/new/a_test.py::test_a new"]

    def test_regression_in_a_done_nodes_scope(self, plan: Path) -> None:
        lines = triage(plan, "FAILED src/old/a_test.py::test_a - boom\n")
        assert lines == ["TRIAGE regression . src/old/a_test.py::test_a old"]

    def test_regression_in_a_done_nodes_test_command(self, plan: Path) -> None:
        lines = triage(plan, "FAILED tests/test_old.py::test_a - boom\n")
        assert lines == ["TRIAGE regression . tests/test_old.py::test_a old"]

    def test_unmapped_for_an_unknown_path(self, plan: Path) -> None:
        lines = triage(plan, "FAILED elsewhere/x.py::test_a - boom\n")
        assert lines == ["TRIAGE_UNMAPPED . elsewhere/x.py::test_a"]

    def test_a_tsc_error_line_is_a_failure_of_its_path(self, plan: Path) -> None:
        lines = triage(
            plan,
            "src/new/a.ts(3,4): error TS2304: Cannot find name 'x'.\n",
            "--unmerged",
            "new",
        )
        assert lines == ["TRIAGE unbuilt . src/new/a.ts new"]

    def test_a_pretty_tsc_error_line_is_a_failure_of_its_path(self, plan: Path) -> None:
        lines = triage(plan, "src/old/a.ts:3:4 - error TS2304: Cannot find name 'x'.\n")
        assert lines == ["TRIAGE regression . src/old/a.ts old"]

    def test_a_mypy_error_line_is_a_failure_of_its_path(self, plan: Path) -> None:
        lines = triage(
            plan,
            "src/new/a.py:12: error: Name 'x' is not defined\n",
            "--unmerged",
            "new",
        )
        assert lines == ["TRIAGE unbuilt . src/new/a.py new"]

    def test_a_red_log_with_only_an_error_ts_line_is_unmapped(self, plan: Path) -> None:
        lines = triage(plan, "error TS2304: Cannot find name 'x'.\n")
        assert lines == ["TRIAGE_UNMAPPED . check-wave-root.log"]

    def test_a_red_log_with_only_a_failed_check_command_is_unmapped(
        self, plan: Path
    ) -> None:
        lines = triage(plan, "`just lint` exited 1\n")
        assert lines == ["TRIAGE_UNMAPPED . check-wave-root.log"]

    def test_a_green_log_prints_nothing(self, plan: Path) -> None:
        assert not any(triage(plan, "all checks passed\n"))

    def test_merged_list_makes_a_node_done(self, plan: Path) -> None:
        lines = triage(plan, "FAILED src/new/a_test.py::test_a\n", "--merged", "new")
        assert lines == ["TRIAGE regression . src/new/a_test.py::test_a new"]

    def test_not_done_node_outside_the_unmerged_list_is_a_plan_defect(
        self, plan: Path
    ) -> None:
        lines = triage(plan, "FAILED src/new/a_test.py::test_a\n", "--unmerged", "old")
        assert lines == ["TRIAGE plan-defect . src/new/a_test.py::test_a new"]

    def test_unmerged_list_makes_a_node_not_done(self, plan: Path) -> None:
        lines = triage(plan, "FAILED src/old/a_test.py::test_a\n", "--unmerged", "old")
        assert lines == ["TRIAGE unbuilt . src/old/a_test.py::test_a old"]
