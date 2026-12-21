"""Tests for the eagle-vision skill's prs command."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING

from conftest import load_skill_script, skill_script_path
import pytest

if TYPE_CHECKING:
    from pathlib import Path
    from types import ModuleType


@pytest.fixture
def mod() -> ModuleType:
    """Load the focus script as a module."""
    return load_skill_script("eagle-vision", "focus.py")


def plan_dir(mod: ModuleType, tmp_path: Path, *dirs: str) -> Path:
    """A single plan dir, or a parent of plan dirs named dirs."""
    if not dirs:
        base = tmp_path / "plan"
        mod.cmd_init(base)
        return base
    parent = tmp_path / "plans"
    parent.mkdir()
    for name in dirs:
        mod.cmd_init(parent / name)
    return parent


def node(mod: ModuleType, base: Path, name: str, *depends: str, **front: str) -> None:
    """Add a node to the plan dir base, with lead, subject, commit or done set."""
    mod.cmd_add(base, name, {"depends": list(depends)})
    mod.cmd_set_test(base, name, "pytest")
    mod.cmd_set_subject(base, name, front.get("subject", f"feat: {name}"))
    for key in ("lead", "commit"):
        if key in front:
            mod.set_front_line(base, name, key, front[key], key)
    if "done" in front:
        mod.cmd_built(base, name)
        mod.cmd_pass(base, name)


def focus_cmd(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    command: str,
    base: Path,
    *args: str,
) -> tuple[int, list[str]]:
    """Run a focus.py command on a plan dir, returning the exit code and output."""
    capsys.readouterr()
    code = 0
    try:
        mod.run_command(mod.build_parser().parse_args([command, str(base), *args]))
    except SystemExit as exc:
        if isinstance(exc.code, str):
            raise
        code = exc.code or 0
    return code, capsys.readouterr().out.splitlines()


def prs(
    mod: ModuleType, capsys: pytest.CaptureFixture[str], base: Path, *args: str
) -> tuple[int, list[str]]:
    """Run focus.py prs on a plan dir, returning the exit code and the output lines."""
    return focus_cmd(mod, capsys, "prs", base, *args)


def pr_nodes(lines: list[str], key: str) -> list[str]:
    """The node ids and commits listed for one PR."""
    return [ln.split(" ", 2)[2] for ln in lines if ln.startswith(f"PR_NODE {key} ")]


def pr_keys(lines: list[str]) -> list[str]:
    """The keys of the listed PRs."""
    return [ln.split()[1] for ln in lines if ln.startswith("PR ")]


class TestAssignment:
    """Tests for which PR a node lands in."""

    def test_no_lead_nodes_give_one_tail_pr_per_dir_and_no_join_hint(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        parent = plan_dir(mod, tmp_path, "app", "core")
        node(mod, parent / "core", "c1")
        node(mod, parent / "core", "c2", "c1")
        node(mod, parent / "app", "a1", "core/c2")
        code, lines = prs(mod, capsys, parent)
        assert code == 0
        assert lines == [
            "PR app:tail building feat app",
            "PR_NODE app:tail app/a1 -",
            "PR core:tail building feat core",
            "PR_NODE core:tail core/c1 -",
            "PR_NODE core:tail core/c2 -",
        ]
        capsys.readouterr()
        mod.cmd_join(parent / "core")
        assert "lands in" not in capsys.readouterr().err

    def test_an_ancestor_of_two_release_nodes_lands_in_the_earlier_ones_pr(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        node(mod, base, "x")
        node(mod, base, "y")
        node(mod, base, "rel-b", "x", "y", lead="release")
        node(mod, base, "rel-a", "x", lead="release")
        _, lines = prs(mod, capsys, base)
        assert pr_keys(lines) == ["rel-a", "rel-b"]
        assert pr_nodes(lines, "rel-a") == ["x -"]
        assert pr_nodes(lines, "rel-b") == ["y -"]

    def test_a_node_depending_on_a_release_node_lands_in_a_later_pr(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        node(mod, base, "x")
        node(mod, base, "r1", "x", lead="release")
        node(mod, base, "y", "r1")
        node(mod, base, "r2", "y", lead="release")
        _, lines = prs(mod, capsys, base)
        assert pr_keys(lines) == ["r1", "r2"]
        assert pr_nodes(lines, "r1") == ["x -"]
        assert pr_nodes(lines, "r2") == ["y -"]

    def test_a_cross_dir_ancestor_does_not_split_its_own_dirs_pr(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        parent = plan_dir(mod, tmp_path, "app", "core")
        node(mod, parent / "core", "c1")
        node(mod, parent / "core", "c2")
        node(mod, parent / "app", "a1", "core/c1")
        node(mod, parent / "app", "ar", "a1", lead="release")
        _, lines = prs(mod, capsys, parent)
        assert pr_keys(lines) == ["app/ar", "core:tail"]
        assert pr_nodes(lines, "core:tail") == ["core/c1 -", "core/c2 -"]
        assert pr_nodes(lines, "app/ar") == ["app/a1 -"]

    def test_a_step_node_splits_no_pr(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        node(mod, base, "x")
        node(mod, base, "s", "x", lead="step")
        node(mod, base, "y", "s")
        _, lines = prs(mod, capsys, base)
        assert pr_keys(lines) == ["plan:tail"]
        assert pr_nodes(lines, "plan:tail") == ["x -", "y -"]

    def test_a_lead_node_is_in_no_pr_and_an_empty_tail_is_not_printed(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        node(mod, base, "x")
        node(mod, base, "r", "x", lead="release")
        node(mod, base, "s", "r", lead="step")
        _, lines = prs(mod, capsys, base)
        assert lines == ["PR r building feat plan", "PR_NODE r x -"]

    def test_an_unknown_lead_value_fails_naming_it(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        node(mod, base, "x", lead="maybe")
        with pytest.raises(SystemExit, match="maybe"):
            prs(mod, capsys, base)


class TestCommits:
    """Tests for the commits listed for a PR."""

    def test_a_pr_lists_only_its_own_nodes_commits_in_wave_then_id_order(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        node(mod, base, "x2", commit="c2")
        node(mod, base, "x1", commit="c1")
        node(mod, base, "r1", "x1", "x2", lead="release")
        node(mod, base, "later", "r1", commit="c3")
        _, lines = prs(mod, capsys, base)
        assert pr_nodes(lines, "r1") == ["x1 c1", "x2 c2"]
        assert pr_nodes(lines, "plan:tail") == ["later c3"]


class TestDue:
    """Tests for when a PR is due to open and merge."""

    def test_a_pr_is_not_due_while_one_of_its_nodes_is_not_done(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        node(mod, base, "x")
        node(mod, base, "r1", "x", lead="release")
        _, lines = prs(mod, capsys, base)
        assert lines[0] == "PR r1 building feat plan"
        assert prs(mod, capsys, base, "--due") == (0, [])
        mod.cmd_built(base, "x")
        mod.cmd_pass(base, "x")
        assert prs(mod, capsys, base, "--due") == (0, ["PR_OPEN r1 feat"])

    def test_an_interface_node_is_in_no_pr_so_the_pr_is_due_once_its_nodes_are_done(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        mod.cmd_add(base, "maker", {"outputs": ["Thing"]})
        mod.cmd_add(base, "user", {"inputs": ["Thing"]})
        for name in ("maker", "user"):
            mod.cmd_set_subject(base, name, f"feat: {name}")
        mod.cmd_join(base)
        node(mod, base, "r1", "maker", "user", lead="release")
        _, lines = prs(mod, capsys, base)
        assert pr_nodes(lines, "r1") == ["maker -", "user -"]
        for done in ("maker", "user"):
            mod.cmd_built(base, done)
            mod.cmd_pass(base, done)
        assert prs(mod, capsys, base, "--due") == (0, ["PR_OPEN r1 feat"])

    def test_a_pr_is_not_due_while_an_earlier_pr_holding_an_ancestor_is_unmerged(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        node(mod, base, "x", done="1")
        node(mod, base, "r1", "x", lead="release", done="1")
        node(mod, base, "y", "r1", done="1")
        node(mod, base, "r2", "y", lead="release", done="1")
        assert prs(mod, capsys, base, "--due") == (0, ["PR_OPEN r1 feat"])
        assert prs(mod, capsys, base, "--mark", "r1", "open") == (
            0,
            ["PR_MARK r1 open"],
        )
        assert prs(mod, capsys, base, "--due") == (0, ["PR_MERGE r1"])
        _, lines = prs(mod, capsys, base)
        assert [ln for ln in lines if ln.startswith("PR ")] == [
            "PR r1 open feat plan",
            "PR r2 waiting feat plan",
        ]
        prs(mod, capsys, base, "--mark", "r1", "merged")
        assert prs(mod, capsys, base, "--due") == (0, ["PR_OPEN r2 feat"])

    def test_a_pr_is_not_due_to_merge_while_a_lead_ancestor_is_not_done(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        node(mod, base, "s", lead="step")
        node(mod, base, "x", "s", done="1")
        node(mod, base, "r", "x", lead="release")
        prs(mod, capsys, base, "--mark", "r", "open")
        assert prs(mod, capsys, base, "--due") == (0, [])
        mod.cmd_built(base, "s")
        mod.cmd_pass(base, "s")
        assert prs(mod, capsys, base, "--due") == (0, ["PR_MERGE r"])

    def test_a_tail_merges_once_it_is_open_and_the_other_prs_of_its_dir_merged(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        node(mod, base, "x", done="1")
        node(mod, base, "r", "x", lead="release")
        node(mod, base, "y", done="1")
        prs(mod, capsys, base, "--mark", "plan:tail", "open")
        assert prs(mod, capsys, base, "--due") == (0, ["PR_OPEN r feat"])
        prs(mod, capsys, base, "--mark", "r", "merged")
        assert prs(mod, capsys, base, "--due") == (0, ["PR_MERGE plan:tail"])

    def test_an_unknown_mark_state_fails_naming_it(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        node(mod, base, "x")
        with pytest.raises(SystemExit, match="closed"):
            prs(mod, capsys, base, "--mark", "plan:tail", "closed")


class TestTitle:
    """Tests for the title type a PR requires."""

    def test_a_pr_holding_a_breaking_subject_requires_a_breaking_title(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        node(mod, base, "x", subject="feat(a)!: change the api")
        node(mod, base, "r1", "x", lead="release")
        assert prs(mod, capsys, base, "--check-title", "r1", "feat: change") == (
            1,
            ["TITLE_FAIL r1 want feat!"],
        )
        assert prs(mod, capsys, base, "--check-title", "r1", "feat(a)!: change") == (
            0,
            ["TITLE_OK r1"],
        )

    def test_the_type_is_feat_if_any_node_is_feat_else_fix_else_the_first(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        node(mod, base, "a", subject="docs: a")
        node(mod, base, "b", subject="fix: b")
        node(mod, base, "c", subject="feat: c")
        node(mod, base, "r1", "a", "b", "c", lead="release")
        node(mod, base, "d", "r1", subject="docs: d")
        node(mod, base, "e", "r1", subject="fix: e")
        node(mod, base, "r2", "d", "e", lead="release")
        node(mod, base, "f", "r2", subject="refactor: f")
        node(mod, base, "g", "r2", subject="docs: g")
        node(mod, base, "r3", "f", "g", lead="release")
        _, lines = prs(mod, capsys, base)
        assert [ln for ln in lines if ln.startswith("PR ")] == [
            "PR r1 building feat plan",
            "PR r2 building fix plan",
            "PR r3 building refactor plan",
        ]

    def test_a_pr_of_nodes_typed_only_by_scope_takes_that_type(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        typed(mod, base, "x", scope=["docs/guide.txt"])
        mod.cmd_add(base, "r1", {"depends": ["x"]})
        mod.set_front_line(base, "r1", "lead", "release", "lead")
        assert prs(mod, capsys, base, "--check-title", "r1", "docs: guide") == (
            0,
            ["TITLE_OK r1"],
        )


class TestJoinHint:
    """Tests for join's hint of a node that no release node depends on."""

    def test_join_names_a_node_that_lands_in_the_tail_for_want_of_a_release_dependent(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        node(mod, base, "x")
        node(mod, base, "y", "x")
        node(mod, base, "r", "x", lead="release")
        node(mod, base, "z", "r")
        capsys.readouterr()
        mod.cmd_join(base)
        assert [
            ln for ln in capsys.readouterr().err.splitlines() if "lands in" in ln
        ] == [
            (
                "warning: y lands in plan:tail "
                "only because no lead: release node depends on it"
            )
        ]


class TestCli:
    """Tests for prs run as focus.py's main script."""

    @pytest.mark.real_io
    def test_a_focus_error_from_a_helper_prints_its_message_and_exits_1(
        self, mod: ModuleType, tmp_path: Path
    ) -> None:
        base = plan_dir(mod, tmp_path)
        node(mod, base, "x")
        (base / "nodes" / "x.md").write_text("no front matter\n")
        result = subprocess.run(
            [
                sys.executable,
                str(skill_script_path("eagle-vision", "focus.py")),
                "prs",
                str(base),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 1
        assert "missing front matter" in result.stderr
        assert "Traceback" not in result.stderr


class TestSetLead:
    """Tests for the set-lead command."""

    def test_release_is_written_to_the_node(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        node(mod, base, "x")
        assert focus_cmd(mod, capsys, "set-lead", base, "x", "release") == (
            0,
            ["x lead: release"],
        )
        assert "lead: release" in (base / "nodes" / "x.md").read_text()

    def test_a_done_node_is_refused(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        node(mod, base, "x", done="1")
        with pytest.raises(SystemExit, match="'x' is done: its lead is fixed"):
            focus_cmd(mod, capsys, "set-lead", base, "x", "step")


def typed(mod: ModuleType, base: Path, name: str, **links: list[str]) -> None:
    """Add a node with the given links and no stored subject."""
    mod.cmd_add(base, name, links)


class TestSubject:
    """Tests for the subject command and the commit type taken from scope."""

    def test_the_type_comes_from_the_scope_when_no_subject_is_stored(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        typed(mod, base, "x", scope=["docs/guide.txt", "README.md/Usage"])
        assert focus_cmd(mod, capsys, "subject", base, "x") == (0, ["docs: x"])

    def test_a_parent_plan_node_is_labelled_with_its_dir(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        parent = plan_dir(mod, tmp_path, "app")
        typed(mod, parent / "app", "x", scope=["tests/a.py"])
        assert focus_cmd(mod, capsys, "subject", parent, "app/x") == (
            0,
            ["test(app): x"],
        )

    def test_a_stored_subject_wins_over_the_scope(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        typed(mod, base, "x", scope=["tests/a.py"])
        mod.cmd_set_subject(base, "x", "fix: x")
        assert focus_cmd(mod, capsys, "subject", base, "x") == (0, ["fix: x"])

    def test_no_subject_and_no_type_exits_1_naming_the_node(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        typed(mod, base, "x", scope=["src/notes.md"])
        with pytest.raises(SystemExit, match="x: no subject and no type from scope"):
            focus_cmd(mod, capsys, "subject", base, "x")

    def test_an_unknown_node_exits_1(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        with pytest.raises(SystemExit, match="unknown node 'nope'"):
            focus_cmd(mod, capsys, "subject", base, "nope")

    @pytest.mark.real_io
    def test_the_hook_falls_back_to_ev_subject_when_the_command_gives_none(
        self, mod: ModuleType, tmp_path: Path
    ) -> None:
        base = plan_dir(mod, tmp_path)
        typed(mod, base, "typed", scope=["tests/a.py"])
        typed(mod, base, "fix-mixed", scope=["src/a.py"])
        hooks = skill_script_path("eagle-vision", "hooks.sh")
        result = subprocess.run(
            [
                "/bin/bash",
                "-c",
                '. "$0"; ev_node_subject typed; ev_node_subject fix-mixed',
                str(hooks),
            ],
            env={**os.environ, "EV_PLAN": str(base)},
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.stdout.splitlines() == ["test: typed", "fix: fix-mixed"]


class TestJoinSubjectWarning:
    """Tests for join's warning of a node with no commit subject."""

    @pytest.mark.real_io
    def test_join_warns_only_of_a_node_with_no_subject_and_no_type(
        self, mod: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        base = plan_dir(mod, tmp_path)
        typed(mod, base, "typed", scope=["tests/a.py"])
        typed(mod, base, "mixed", scope=["src/a.py"])
        capsys.readouterr()
        mod.cmd_join(base)
        warnings = capsys.readouterr().err.splitlines()
        assert [ln for ln in warnings if "no commit subject" in ln] == [
            "warning: mixed has no commit subject, set one with focus.py set-subject"
        ]
