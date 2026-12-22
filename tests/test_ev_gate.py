"""Tests for the gate, probe, tests and checks commands of eagle-vision focus.py."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import TYPE_CHECKING

from conftest import skill_script_path
import pytest
from support.git_repo import git

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [pytest.mark.real_io, pytest.mark.usefixtures("clean_fai_prompts")]
ESCALATE = "widget failed {} rounds: stop and escalate to the lead, do not retry"
HOOKS = """\
ev_deps() { echo "$1" >> "$EV_PLAN/deps.count"; }
ev_build() { [ ! -f "$EV_PLAN/build.fail" ]; }
ev_smoke() { [ ! -f "$EV_PLAN/smoke.fail" ]; }
ev_setup() { echo "$1" >> "$EV_PLAN/setup.count"; }
ev_lint() { cat "$EV_PLAN/lint.out"; [ ! -s "$EV_PLAN/lint.out" ]; }
ev_format() {
  shift 2
  printf '%s\n' "$@" > "$EV_PLAN/format.args"
  [ ! -f "$EV_PLAN/format.fail" ]
}
ev_wave_build() {
  echo "$@" > "$EV_PLAN/wave-build.args"
  [ ! -f "$EV_PLAN/wave.fail" ]
}
"""


@dataclass
class Plan:
    """A plan dir inside a real git repo, and the means to run focus.py on it."""

    repo: Path
    plan: Path
    root: Path

    @property
    def here(self) -> Path:
        """The worktree of node `widget` in wave 0."""
        return self.repo.parent / "repo-ev" / "ev0-widget"

    def focus(self, *args: str) -> tuple[int, str]:
        """Run focus.py, returning its exit code and output."""
        result = subprocess.run(
            [sys.executable, str(skill_script_path("eagle-vision", "focus.py")), *args],
            capture_output=True,
            text=True,
            check=False,
        )
        return result.returncode, result.stdout + result.stderr

    def git(self, *args: str, cwd: Path | None = None) -> str:
        """Run git, returning its output."""
        return git(cwd or self.repo, *args)

    def commit(self, name: str, text: str, cwd: Path | None = None) -> str:
        """Commit a file, returning the new sha."""
        path = (cwd or self.repo) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.git("add", name, cwd=cwd)
        self.git("commit", "-q", "-m", f"add {name}", cwd=cwd)
        return self.git("rev-parse", "HEAD", cwd=cwd)

    def gate(self, *args: str) -> tuple[int, str]:
        """Run `gate widget`."""
        return self.focus("gate", str(self.plan), "widget", *args)

    def tests(self, *args: str) -> tuple[int, str]:
        """Run `tests widget`."""
        return self.focus("tests", str(self.plan), "widget", *args)

    def probe(self, *args: str) -> tuple[int, str]:
        """Run `probe`."""
        return self.focus("probe", str(self.plan), *args)

    def checks(self, step: str, *args: str) -> tuple[int, str]:
        """Run `checks <step>`."""
        return self.focus("checks", str(self.plan), step, *args)

    def lint(self, text: str) -> None:
        """Set what the lint hook prints."""
        (self.plan / "lint.out").write_text(text)

    def flag(self, name: str, on: bool = True) -> None:
        """Set or clear a flag file the hooks read."""
        path = self.plan / name
        if on:
            path.touch()
        else:
            path.unlink(missing_ok=True)

    def baseline(self) -> None:
        """Record the lint baseline with the probe."""
        assert self.probe()[0] == 0

    def start(self) -> None:
        """Create the node worktree."""
        assert self.gate("--step", "add")[0] == 0

    def node_in(self, *commands: str) -> None:
        """Move the node through focus.py commands, such as built and pass."""
        for command in commands:
            assert self.focus(command, str(self.plan), "widget")[0] == 0

    def stage(self, stage: str) -> Path:
        """The node file of `widget` in a stage folder."""
        return self.plan / "nodes" / stage / "widget.md"


@pytest.fixture(scope="module")
def plan_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A git repo holding a plan with one node, widget, and the hooks in build.sh."""
    repo = tmp_path_factory.mktemp("template") / "repo"
    repo.mkdir()
    for args in (
        ("init", "-q", "-b", "main"),
        ("config", "user.email", "ev@example.com"),
        ("config", "user.name", "ev"),
    ):
        git(repo, *args)
    p = Plan(repo, repo / "plan", repo / "plan")
    p.commit("README", "start\n")
    assert p.focus("init", str(p.plan))[0] == 0
    assert (
        p.focus("add", str(p.plan), "widget", "--scope", "widget.py", "tests")[0] == 0
    )
    assert p.focus("set-test", str(p.plan), "widget", "true")[0] == 0
    text = (p.plan / "PLAN.md").read_text()
    text = re.sub(r"## Checks\n", "## Checks\n- `true`\n", text)
    (p.plan / "PLAN.md").write_text(
        re.sub(r"## Collect\n", "## Collect\n- `{test}`\n", text)
    )
    (p.plan / "build.sh").write_text(HOOKS)
    p.lint("")
    return repo


@pytest.fixture
def plan(tmp_path: Path, plan_template: Path) -> Iterator[Plan]:
    """A copy of the template repo."""
    repo = tmp_path / "repo"
    shutil.copytree(plan_template, repo, symlinks=True)
    p = Plan(repo, repo / "plan", Path(f"/tmp/eagle-vision{repo / 'plan'}"))  # ruff: ignore[hardcoded-temp-file]
    yield p
    shutil.rmtree(p.root, ignore_errors=True)


def fake_fai_prompts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int, help_code: int = 0
) -> None:
    """Put a fai-prompts on PATH that prints a finding and exits with code.

    It exits with help_code on --help.
    """
    bin_dir = tmp_path / "fai-bin"
    bin_dir.mkdir(exist_ok=True)
    tool = bin_dir / "fai-prompts"
    tool.write_text(
        '#!/bin/sh\n[ "$1" = test-receipt ] && exec sh -c "$3"\n'
        f'[ "$2" = --help ] && exit {help_code}\n'
        f'echo "src/a.py:1: finding"\nexit {code}\n'
    )
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")


@pytest.fixture
def clean_fai_prompts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the gate's quality step find nothing, never running a real fai-prompts."""
    fake_fai_prompts(tmp_path, monkeypatch, 0)


class TestGateSteps:
    """The steps of `gate`, run one at a time."""

    def test_add_creates_the_worktree_on_the_target(self, plan: Plan) -> None:
        plan.start()
        assert plan.git("branch", "--show-current", cwd=plan.here) == "ev/ev0-widget"
        assert plan.git("rev-parse", "HEAD", cwd=plan.here) == plan.git(
            "rev-parse", "main"
        )

    def test_sync_fast_forwards_to_the_target(self, plan: Plan) -> None:
        plan.start()
        tip = plan.commit("later", "x\n")
        assert plan.gate("--step", "sync") == (0, "")
        assert plan.git("rev-parse", "HEAD", cwd=plan.here) == tip

    def test_sync_reports_local_changes_that_overlap_the_target(
        self, plan: Plan
    ) -> None:
        plan.commit("a", "1\n")
        plan.start()
        plan.commit("a", "2\n")
        (plan.here / "a").write_text("local\n")
        code, out = plan.gate("--step", "sync")
        assert code == 1
        assert out.startswith("GATE_STATE SYNC_FAIL ")

    def test_sync_leaves_a_worktree_with_node_commits(self, plan: Plan) -> None:
        plan.start()
        node = plan.commit("mine", "x\n", cwd=plan.here)
        plan.commit("later", "y\n")
        assert plan.gate("--step", "sync") == (0, "")
        assert plan.git("rev-parse", "HEAD", cwd=plan.here) == node

    def test_deps_install_once_per_target_tip(self, plan: Plan) -> None:
        plan.start()
        for _ in range(2):
            assert plan.gate("--step", "deps") == (0, "")
        counts = plan.plan / "deps.count"
        assert counts.read_text() == "ev0-widget\n"
        plan.commit("later", "x\n")
        plan.gate("--step", "deps")
        assert counts.read_text() == "ev0-widget\nev0-widget\n"

    def test_build_marks_the_node_built(self, plan: Plan) -> None:
        plan.start()
        assert plan.gate("--step", "build") == (0, "")
        assert plan.stage("testing").exists()

    def test_build_failure_fails_the_node(self, plan: Plan) -> None:
        plan.start()
        plan.flag("build.fail")
        code, out = plan.gate("--step", "build")
        assert code == 1
        assert out.startswith("GATE_FAIL build failed ")
        assert (plan.plan / "nodes" / "widget.md").exists()
        assert "build failed" in (plan.plan / "nodes" / "widget.md").read_text()

    def test_unknown_step_is_a_state(self, plan: Plan) -> None:
        assert plan.gate("--step", "nope") == (1, "GATE_STATE unknown step nope\n")

    def test_commit_makes_the_node_commit_and_prints_its_sha(self, plan: Plan) -> None:
        plan.start()
        plan.node_in("built", "pass")
        (plan.here / "widget.py").write_text("x = 1\n")
        code, out = plan.gate("--step", "commit")
        sha = plan.git("rev-parse", "HEAD", cwd=plan.here)
        assert (code, out) == (0, f"GATE_PASS {sha}\n")
        assert plan.git("log", "-1", "--format=%s", cwd=plan.here) == "feat: widget"

    def test_commit_uses_the_subject_set_on_the_node(self, plan: Plan) -> None:
        plan.start()
        subject = "fix(ui): widget, retried"
        assert plan.focus("set-subject", str(plan.plan), "widget", subject)[0] == 0
        plan.node_in("built", "pass")
        assert plan.gate("--step", "commit")[0] == 0
        assert plan.git("log", "-1", "--format=%s", cwd=plan.here) == subject

    def test_commit_reuses_a_commit_already_made(self, plan: Plan) -> None:
        plan.start()
        plan.node_in("built", "pass")
        plan.git("commit", "-q", "--allow-empty", "-m", "feat: widget", cwd=plan.here)
        sha = plan.git("rev-parse", "HEAD", cwd=plan.here)
        assert plan.gate("--step", "commit") == (0, f"GATE_PASS {sha}\n")

    def test_commit_refuses_a_head_that_is_not_the_node_commit(
        self, plan: Plan
    ) -> None:
        plan.start()
        plan.node_in("built", "pass")
        plan.git("commit", "-q", "--allow-empty", "-m", "feat: other", cwd=plan.here)
        assert plan.gate("--step", "commit") == (
            1,
            "GATE_STATE HEAD is not the node commit\n",
        )

    def test_commit_makes_an_empty_commit_for_a_node_with_no_edits(
        self, plan: Plan
    ) -> None:
        plan.start()
        plan.node_in("built", "pass")
        code, out = plan.gate("--step", "commit")
        sha = plan.git("rev-parse", "HEAD", cwd=plan.here)
        assert (code, out) == (0, f"GATE_PASS {sha}\n")
        assert plan.git("log", "-1", "--format=%s", cwd=plan.here) == "feat: widget"

    def test_commit_folds_new_edits_into_the_node_commit(self, plan: Plan) -> None:
        plan.start()
        plan.node_in("built", "pass")
        (plan.here / "widget.py").write_text("x = 1\n")
        assert plan.gate("--step", "commit")[0] == 0
        (plan.here / "widget.py").write_text("x = 2\n")
        code, out = plan.gate("--step", "commit")
        sha = plan.git("rev-parse", "HEAD", cwd=plan.here)
        assert (code, out) == (0, f"GATE_PASS {sha}\n")
        assert plan.git("rev-list", "--count", "main..HEAD", cwd=plan.here) == "1"
        assert plan.git("log", "-1", "--format=%s", cwd=plan.here) == "feat: widget"
        assert plan.git("show", "HEAD:widget.py", cwd=plan.here) == "x = 2"

    def test_commit_refuses_a_node_that_is_not_done(self, plan: Plan) -> None:
        plan.start()
        assert plan.gate("--step", "commit") == (
            1,
            "GATE_STATE the node is not in nodes/done\n",
        )


class TestQuality:
    """The gate's quality step, which runs the push guard's code-quality checks."""

    def test_findings_fail_the_node_with_their_lines(
        self, plan: Plan, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_fai_prompts(tmp_path, monkeypatch, 1)
        plan.start()
        assert plan.gate("--step", "build")[0] == 0
        code, out = plan.gate("--step", "quality")
        assert code == 1
        assert out.startswith("GATE_FAIL quality: findings ")
        assert "GATE_DETAIL src/a.py:1: finding" in out
        assert (plan.plan / "nodes" / "widget.md").exists()

    def test_no_findings_pass(
        self, plan: Plan, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_fai_prompts(tmp_path, monkeypatch, 0)
        plan.start()
        assert plan.gate("--step", "build")[0] == 0
        assert plan.gate("--step", "quality") == (0, "")

    def test_a_fai_prompts_without_quality_check_is_skipped_with_a_visible_line(
        self, plan: Plan, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_fai_prompts(tmp_path, monkeypatch, 2, help_code=2)
        plan.start()
        assert plan.gate("--step", "build")[0] == 0
        assert plan.gate("--step", "quality") == (
            0,
            "GATE_NOTE quality: skipped, installed fai-prompts has no quality-check\n",
        )


class TestGateFull:
    """`gate` without a step."""

    def test_passes_commits_and_marks_the_node_done(self, plan: Plan) -> None:
        plan.baseline()
        plan.start()
        (plan.here / "widget.py").write_text("x = 1\n")
        code, out = plan.gate()
        sha = plan.git("rev-parse", "HEAD", cwd=plan.here)
        assert (code, out) == (0, f"GATE_PASS {sha}\n")
        assert plan.stage("done").exists()
        assert (plan.root / "ev0-widget.gate-rounds").read_text() == "pass\n"

    def test_a_failing_node_test_sends_the_node_back(self, plan: Plan) -> None:
        plan.baseline()
        plan.start()
        assert plan.focus("set-test", str(plan.plan), "widget", "false")[0] == 0
        code, out = plan.gate()
        assert code == 1
        assert out.startswith("GATE_FAIL ")
        assert (plan.plan / "nodes" / "widget.md").exists()

    def test_the_third_failed_round_is_the_last(self, plan: Plan) -> None:
        plan.baseline()
        plan.start()
        plan.flag("build.fail")
        for _ in range(3):
            assert plan.gate()[0] == 1
        assert (plan.root / "ev0-widget.gate-rounds").read_text() == "fail\n" * 3
        plan.flag("build.fail", on=False)
        code, out = plan.gate()
        assert (code, out) == (1, f"GATE_ESCALATE {ESCALATE.format(3)}\n")
        assert not plan.stage("done").exists()

    @pytest.mark.parametrize(
        ("owner_scope", "files", "reason"),
        [
            ([], ["stray.py"], "stray.py (no owner)"),
            (["stray.py"], ["stray.py"], "stray.py (owner gadget)"),
            (
                ["other.py"],
                ["other.py", "stray.py"],
                "other.py (owner gadget), stray.py (no owner)",
            ),
        ],
    )
    def test_a_change_outside_the_scope_escalates_without_a_fix_round(
        self,
        plan: Plan,
        owner_scope: list[str],
        files: list[str],
        reason: str,
    ) -> None:
        plan.baseline()
        plan.start()
        if owner_scope:
            plan.focus("add", str(plan.plan), "gadget", "--scope", *owner_scope)
        for name in files:
            (plan.here / name).write_text("x = 1\n")
        code, out = plan.gate()
        assert code == 1
        assert out.startswith("GATE_ESCALATE ")
        assert f"outside scope: {reason}" in out
        assert f"focus.py link {plan.plan} widget --scope" in out
        assert "focus.py unlink" in out
        assert (plan.plan / "nodes" / "widget.md").exists()

    def test_a_single_step_ignores_the_round_cap(self, plan: Plan) -> None:
        plan.start()
        (plan.root / "ev0-widget.gate-rounds").write_text("fail\nfail\n")
        assert plan.gate("--step", "deps") == (0, "")
        assert (plan.root / "ev0-widget.gate-rounds").read_text() == "fail\nfail\n"

    def test_a_pass_after_one_fail_is_recorded(self, plan: Plan) -> None:
        plan.baseline()
        plan.start()
        plan.flag("build.fail")
        assert plan.gate()[0] == 1
        plan.flag("build.fail", on=False)
        (plan.here / "widget.py").write_text("x = 1\n")
        assert plan.gate()[0] == 0
        assert (plan.root / "ev0-widget.gate-rounds").read_text() == "fail\npass\n"


class TestPiWorktree:
    """`--worktree` runs the node in one given checkout."""

    def test_gate_skips_the_add_and_sync_steps(
        self, plan: Plan, tmp_path: Path
    ) -> None:
        here = tmp_path / "here"
        plan.git("worktree", "add", "-q", "-b", "mine", str(here), "main")
        plan.commit("later", "x\n")
        code, out = plan.gate("--worktree", str(here))
        assert (code, out) == (
            1,
            "GATE_STATE no lint baseline for " + out.split()[-1] + "\n",
        )
        assert not plan.here.exists()
        assert plan.git("rev-parse", "HEAD", cwd=here) != plan.git("rev-parse", "main")

    def test_gate_commits_in_the_given_checkout(
        self, plan: Plan, tmp_path: Path
    ) -> None:
        here = tmp_path / "here"
        plan.git("worktree", "add", "-q", "-b", "mine", str(here), "main")
        assert plan.probe("--worktree", str(here))[0] == 0
        (here / "widget.py").write_text("x = 1\n")
        code, out = plan.gate("--worktree", str(here))
        assert (code, out) == (
            0,
            f"GATE_PASS {plan.git('rev-parse', 'HEAD', cwd=here)}\n",
        )
        assert not plan.here.exists()


class TestProbe:
    """`probe` and the lint baseline."""

    def test_probe_builds_and_records_the_baseline(self, plan: Plan) -> None:
        plan.lint(f"{plan.repo}-ev/ev-probe/a.py:3:1: E1 bad\n")
        assert plan.probe() == (0, "")
        base = plan.root / "lint-base"
        (txt,) = base.glob("*.txt")
        assert txt.read_text() == "a.py: E1 bad\n"
        assert next(base.glob("*.rc")).read_text() == "1\n"
        assert (plan.repo.parent / "repo-ev" / "ev-probe").is_dir()

    def test_the_baseline_is_recorded_once_per_target_tip(self, plan: Plan) -> None:
        plan.lint("a.py:3: E1 bad\n")
        plan.baseline()
        plan.lint("b.py:1: E2 worse\n")
        plan.baseline()
        (txt,) = (plan.root / "lint-base").glob("*.txt")
        assert txt.read_text() == "a.py: E1 bad\n"
        plan.commit("later", "x\n")
        plan.baseline()
        assert len(list((plan.root / "lint-base").glob("*.txt"))) == 2

    def test_a_failed_smoke_fails_the_probe(self, plan: Plan) -> None:
        plan.flag("smoke.fail")
        code, out = plan.probe()
        assert code == 1
        assert out.startswith("GATE_FAIL smoke failed ")
        assert not list((plan.root / "lint-base").glob("*"))

    def test_the_probe_runs_the_build_setup(self, plan: Plan) -> None:
        assert plan.probe()[0] == 0
        assert (plan.plan / "setup.count").read_text() == "ev-probe\n"

    def test_a_probe_records_its_round(self, plan: Plan) -> None:
        assert plan.probe(".") == (0, "")
        assert (plan.root / "ev-probe.probe-rounds").read_text() == "pass\n"


class TestLint:
    """The gate's lint step against the baseline."""

    def test_old_findings_pass_even_when_their_line_moved(self, plan: Plan) -> None:
        plan.lint("a.py:3:1: E1 bad\n")
        plan.baseline()
        plan.start()
        plan.lint(f"{plan.here}/a.py:40: E1 bad\n")
        assert plan.gate("--step", "lint") == (0, "")

    def test_new_findings_fail_the_node(self, plan: Plan) -> None:
        plan.lint("a.py:3: E1 bad\n")
        plan.baseline()
        plan.start()
        assert plan.gate("--step", "build")[0] == 0
        plan.lint("a.py:3: E1 bad\nb.py:1: E2 worse\n")
        code, out = plan.gate("--step", "lint")
        assert code == 1
        assert out.startswith("GATE_FAIL lint: new findings ")
        assert "b.py: E2 worse" in out
        assert "a.py" not in out
        assert (plan.plan / "nodes" / "widget.md").exists()

    def test_a_new_non_zero_exit_fails_when_the_baseline_exited_zero(
        self, plan: Plan
    ) -> None:
        plan.baseline()
        plan.start()
        plan.node_in("built")
        plan.lint("lint crashed\n")
        code, out = plan.gate("--step", "lint")
        assert code == 1
        assert out.startswith("GATE_FAIL lint exited 1, baseline 0 ")

    def test_a_missing_baseline_is_a_state(self, plan: Plan) -> None:
        plan.start()
        code, out = plan.gate("--step", "lint")
        assert code == 1
        assert out.startswith("GATE_STATE no lint baseline for ")

    def test_a_done_node_skips_lint(self, plan: Plan) -> None:
        plan.start()
        plan.gate("--step", "build")
        assert plan.focus("pass", str(plan.plan), "widget")[0] == 0
        assert plan.gate("--step", "lint") == (0, "")

    def test_the_lint_command_reports_new_findings_and_keeps_the_stage(
        self, plan: Plan
    ) -> None:
        plan.lint("a.py:3: E1 bad\n")
        plan.baseline()
        plan.start()
        plan.node_in("built")
        plan.lint("a.py:3: E1 bad\nb.py:1: E2 worse\n")
        code, out = plan.focus("lint", str(plan.plan), "widget")
        assert code == 1
        assert out.startswith("GATE_FAIL lint: new findings ")
        assert "b.py: E2 worse" in out
        assert plan.stage("testing").exists()
        assert not (plan.root / "ev0-widget.gate-rounds").exists()

    def test_the_lint_command_installs_deps_and_passes_on_old_findings(
        self, plan: Plan
    ) -> None:
        plan.lint("a.py:3: E1 bad\n")
        plan.baseline()
        plan.start()
        plan.lint(f"{plan.here}/a.py:40: E1 bad\n")
        (plan.here / "widget.py").write_text("x = 1\n")
        assert plan.focus("lint", str(plan.plan), "widget") == (0, "")
        assert (plan.plan / "deps.count").read_text().endswith("ev0-widget\n")
        assert (plan.plan / "format.args").read_text() == "widget.py\n"

    def test_new_files_are_intent_to_add_before_lint(self, plan: Plan) -> None:
        plan.baseline()
        plan.start()
        (plan.here / "fresh.py").write_text("x = 1\n")
        assert plan.gate("--step", "lint") == (0, "")
        assert "fresh.py" in plan.git("ls-files", cwd=plan.here).split()


class TestFormat:
    """The gate's format step on the files the node changed."""

    def test_the_format_step_gets_only_the_changed_files(self, plan: Plan) -> None:
        plan.baseline()
        plan.start()
        (plan.here / "widget.py").write_text("x = 1\n")
        assert plan.gate("--step", "format") == (0, "")
        assert (plan.plan / "format.args").read_text() == "widget.py\n"

    def test_a_failed_format_fails_the_node(self, plan: Plan) -> None:
        plan.baseline()
        plan.start()
        plan.node_in("built")
        (plan.here / "widget.py").write_text("x = 1\n")
        plan.flag("format.fail")
        code, out = plan.gate("--step", "format")
        assert code == 1
        assert out.startswith("GATE_FAIL format failed ")
        assert (plan.plan / "nodes" / "widget.md").exists()

    def test_committed_test_files_are_not_formatted(self, plan: Plan) -> None:
        plan.start()
        (plan.here / "widget.py").write_text("x = 1\n")
        (plan.here / "tests").mkdir()
        (plan.here / "tests" / "test_widget.py").write_text("def test(): ...\n")
        head = plan.git("rev-parse", "HEAD", cwd=plan.here)
        (plan.root / "ev0-widget.tests").write_text(f"{head} tests/test_widget.py\n")
        assert plan.gate("--step", "format") == (0, "")
        assert (plan.plan / "format.args").read_text() == "widget.py\n"

    def test_no_changed_file_skips_the_hook(self, plan: Plan) -> None:
        plan.start()
        assert plan.gate("--step", "format") == (0, "")
        assert not (plan.plan / "format.args").exists()


class TestTests:
    """The `tests` command and the test commit record."""

    def test_the_commit_record_names_the_test_files(self, plan: Plan) -> None:
        plan.start()
        sha = plan.commit("tests/test_widget.py", "def test(): ...\n", plan.here)
        assert plan.tests("--commit", sha, "--step", "files") == (0, "TESTS_OK\n")
        record = plan.root / "ev0-widget.tests"
        assert record.read_text() == f"{sha} tests/test_widget.py\n"

    def test_a_commit_without_test_files_is_missing_tests(self, plan: Plan) -> None:
        plan.start()
        sha = plan.commit("widget.py", "x = 1\n", plan.here)
        assert plan.tests("--commit", sha, "--step", "files") == (1, "TESTS_MISSING\n")
        assert not (plan.root / "ev0-widget.tests").exists()

    def test_without_a_commit_the_uncommitted_test_files_count(
        self, plan: Plan
    ) -> None:
        plan.start()
        assert plan.tests("--step", "files") == (1, "TESTS_MISSING\n")
        (plan.here / "tests").mkdir()
        (plan.here / "tests" / "test_widget.py").write_text("def test(): ...\n")
        assert plan.tests("--step", "files") == (0, "TESTS_OK\n")
        record = plan.root / "ev0-widget.tests"
        assert record.read_text() == "- tests/test_widget.py\n"

    def test_test_files_outside_the_node_scope_are_rejected(self, plan: Plan) -> None:
        plan.start()
        sha = plan.commit("shared/test_other.py", "def test(): ...\n", plan.here)
        assert plan.tests("--commit", sha, "--step", "files") == (
            1,
            "TESTS_OUTSIDE_SCOPE shared/test_other.py\n",
        )
        assert not (plan.root / "ev0-widget.tests").exists()

    def test_build_failure_is_a_state(self, plan: Plan) -> None:
        plan.start()
        plan.flag("build.fail")
        code, out = plan.tests("--step", "build")
        assert code == 1
        assert out.startswith("TESTS_STATE build failed ")
        assert "tests-ev0-widget-1-build.log" in out

    def test_collect_succeeds_when_the_test_command_selects_tests(
        self, plan: Plan
    ) -> None:
        plan.start()
        assert plan.tests("--step", "collect") == (0, "TESTS_COLLECTED\n")

    def test_collect_reports_empty_selection(self, plan: Plan) -> None:
        plan.start()
        assert plan.focus("set-test", str(plan.plan), "widget", "false")[0] == 0
        code, out = plan.tests("--step", "collect")
        assert code == 1
        assert out.startswith("TESTS_EMPTY ")

    def test_collect_succeeds_when_the_tests_import_what_the_node_adds(
        self, plan: Plan
    ) -> None:
        plan.start()
        assert (
            plan.focus(
                "set-test", str(plan.plan), "widget", "python3 -c 'import widget_new'"
            )[0]
            == 0
        )
        assert plan.tests("--step", "collect") == (0, "TESTS_COLLECTED\n")

    def test_a_full_run_passes_all_steps(self, plan: Plan) -> None:
        plan.start()
        sha = plan.commit("tests/test_widget.py", "def test(): ...\n", plan.here)
        code, out = plan.tests("--commit", sha)
        assert (code, out) == (0, "TESTS_OK\nTESTS_COLLECTED\n")
        assert (plan.root / "ev0-widget.tests-rounds").read_text() == "pass\n"

    def test_the_second_failed_round_is_the_last(self, plan: Plan) -> None:
        plan.start()
        for _ in range(2):
            assert plan.tests()[0] == 1
        code, out = plan.tests()
        assert (code, out) == (1, f"TESTS_ESCALATE {ESCALATE.format(2)}\n")


class TestTestsChanged:
    """The gate's check step against the test commit record."""

    def recorded(self, plan: Plan) -> str:
        """Build the node and record its test commit."""
        plan.start()
        sha = plan.commit("tests/test_widget.py", "def test(): ...\n", plan.here)
        assert plan.tests("--commit", sha, "--step", "files")[0] == 0
        assert plan.gate("--step", "build")[0] == 0
        return sha

    def test_unchanged_tests_let_the_check_pass(self, plan: Plan) -> None:
        self.recorded(plan)
        assert plan.gate("--step", "check") == (0, "")
        assert plan.stage("done").exists()

    def test_changed_tests_escalate(self, plan: Plan) -> None:
        sha = self.recorded(plan)
        (plan.here / "tests" / "test_widget.py").write_text("def test(): assert 1\n")
        code, out = plan.gate("--step", "check")
        assert code == 1
        assert out.startswith(
            f"GATE_FAIL tests changed since test commit {sha}, escalate "
        )
        assert "GATE_DETAIL +def test(): assert 1" in out
        assert not plan.stage("done").exists()

    def test_committed_changes_to_the_tests_escalate_too(self, plan: Plan) -> None:
        sha = self.recorded(plan)
        plan.commit("tests/test_widget.py", "def test(): assert 2\n", plan.here)
        code, out = plan.gate("--step", "check")
        assert code == 1
        assert f"tests changed since test commit {sha}" in out

    def test_other_changed_files_do_not(self, plan: Plan) -> None:
        self.recorded(plan)
        (plan.here / "widget.py").write_text("x = 1\n")
        assert plan.gate("--step", "check") == (0, "")

    def uncommitted(self, plan: Plan, committed: bool = False) -> Path:
        """Build the node and record a test file that was never committed."""
        if committed:
            plan.commit("tests/test_widget.py", "def test(): ...\n")
        plan.start()
        path = plan.here / "tests" / "test_widget.py"
        path.parent.mkdir(exist_ok=True)
        path.write_text("def test(): assert 1\n")
        assert plan.tests("--step", "files")[0] == 0
        assert plan.gate("--step", "build")[0] == 0
        return path

    def test_an_uncommitted_test_that_is_deleted_escalates(self, plan: Plan) -> None:
        self.uncommitted(plan).unlink()
        code, out = plan.gate("--step", "check")
        assert code == 1
        assert "GATE_FAIL tests removed or reverted since tests check, escalate " in out
        assert "GATE_DETAIL tests/test_widget.py" in out

    def test_an_uncommitted_test_reverted_to_the_target_escalates(
        self, plan: Plan
    ) -> None:
        self.uncommitted(plan, committed=True).write_text("def test(): ...\n")
        code, out = plan.gate("--step", "check")
        assert code == 1
        assert "tests removed or reverted since tests check, escalate" in out

    def test_a_test_the_writer_deleted_is_not_recorded(self, plan: Plan) -> None:
        plan.commit("tests/test_old.py", "def test(): ...\n")
        plan.start()
        (plan.here / "tests" / "test_old.py").unlink()
        (plan.here / "tests" / "test_widget.py").write_text("def test(): ...\n")
        assert plan.tests("--step", "files") == (0, "TESTS_OK\n")
        assert plan.gate("--step", "build")[0] == 0
        assert plan.gate("--step", "check") == (0, "")

    @pytest.mark.parametrize("in_target", [False, True])
    def test_an_edited_or_new_uncommitted_test_passes(
        self, plan: Plan, in_target: bool
    ) -> None:
        self.uncommitted(plan, committed=in_target)
        assert plan.gate("--step", "check") == (0, "")


class TestGateChecks:
    """The gate's check step runs the plan's Checks unless build.sh opts out."""

    def red_checks(self, plan: Plan) -> None:
        """Build the node and make a plan Check fail."""
        text = (plan.plan / "PLAN.md").read_text().replace("- `true`", "- `exit 3`")
        (plan.plan / "PLAN.md").write_text(text)
        plan.start()
        assert plan.gate("--step", "build")[0] == 0

    def test_a_failing_check_fails_the_gate_naming_the_command(
        self, plan: Plan
    ) -> None:
        self.red_checks(plan)
        code, out = plan.gate("--step", "check")
        assert code == 1
        assert "GATE_FAIL fail widget: `exit 3` exited 3 " in out
        assert not plan.stage("done").exists()

    def test_build_sh_can_limit_the_gate_to_the_node_tests(self, plan: Plan) -> None:
        self.red_checks(plan)
        with (plan.plan / "build.sh").open("a") as hooks:
            hooks.write("EV_GATE_CHECKS=node\n")
        assert plan.gate("--step", "check") == (0, "")
        assert plan.stage("done").exists()


class TestReset:
    """The `reset` command."""

    def test_clears_the_round_history_of_the_node_in_every_wave(
        self, plan: Plan
    ) -> None:
        plan.root.mkdir(parents=True, exist_ok=True)
        names = ("ev0-widget.gate-rounds", "ev3-widget.tests-rounds")
        kept = ("ev0-gadget.gate-rounds", "ev0-x-widget.gate-rounds", "ev0-widget.deps")
        for name in (*names, *kept):
            (plan.root / name).write_text("fail\nfail\n")
        assert plan.focus("reset", str(plan.plan), "widget") == (
            0,
            "reset widget: 2 round files\n",
        )
        assert not [n for n in names if (plan.root / n).exists()]
        assert all((plan.root / n).exists() for n in kept)


class TestChecks:
    """The `checks` command."""

    def test_base_records_the_target_tip_once(self, plan: Plan) -> None:
        tip = plan.git("rev-parse", "main")
        assert plan.checks("base", "--touched", ".") == (0, "")
        base = plan.root / "wave-0" / "run" / "merge-base-."
        assert base.read_text() == f"{tip}\n"
        plan.commit("later", "x\n")
        plan.checks("base", "--touched", ".")
        assert base.read_text() == f"{tip}\n"

    def test_wave_build_gets_each_dir_with_its_base(self, plan: Plan) -> None:
        tip = plan.git("rev-parse", "main")
        plan.checks("base", "--touched", ".")
        code, out = plan.checks("wave-build", "--touched", ".")
        assert code == 0
        assert re.fullmatch(r"CHECK_OK workspace \S+wave-build\.log\n", out)
        assert (plan.plan / "wave-build.args").read_text() == f".={tip}\n"

    def test_wave_build_without_a_base_is_a_state(self, plan: Plan) -> None:
        code, out = plan.checks("wave-build", "--touched", ".")
        assert code == 1
        assert out == "CHECK_STATE no merge base for .: run checks base first\n"
        assert not (plan.plan / "wave-build.args").exists()

    def test_a_red_wave_build_is_reported_and_exits_zero(self, plan: Plan) -> None:
        plan.checks("base", "--touched", ".")
        plan.flag("wave.fail")
        code, out = plan.checks("wave-build", "--touched", ".")
        assert code == 0
        assert out.startswith("CHECK_FAIL workspace ")

    def test_check_wave_runs_the_plan_checks_of_a_dir(self, plan: Plan) -> None:
        code, out = plan.checks("cw-.")
        assert code == 0
        assert re.fullmatch(r"CHECK_OK \. \S+check-wave-root\.log\n", out)

    def test_a_red_check_wave_lists_the_failing_checks(self, plan: Plan) -> None:
        text = (plan.plan / "PLAN.md").read_text()
        (plan.plan / "PLAN.md").write_text(text.replace("- `true`\n", "- `false`\n", 1))
        code, out = plan.checks("cw-.")
        assert code == 0
        assert out.splitlines()[0].startswith("CHECK_FAIL . ")
        assert "CHECK_DETAIL . `false` exited 1" in out

    def test_unknown_step_is_a_state(self, plan: Plan) -> None:
        assert plan.checks("nope") == (1, "CHECK_STATE unknown step nope\n")
