"""Tests for the eagle-vision skill's build-wave workflow script."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
from contextlib import redirect_stdout
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest import mock

import pytest
from conftest import (
    assert_runner_line_makes_state_dir,
    ev_scripts,
    GIT_TEST_IDENTITY,
    git_environ,
    load_skill_script,
    point_git_at_decoy,
)

_SKILL = (
    Path(__file__).parent.parent
    / "src"
    / "llm_prompts"
    / "prompts"
    / "shared"
    / "skills"
    / "eagle-vision"
)
_HARNESS = Path(__file__).parent / "build_wave_harness.mjs"

pytestmark = [
    pytest.mark.skipif(shutil.which("node") is None, reason="node missing"),
    pytest.mark.real_io,
]


@cache
def _focus_module() -> ModuleType:
    """The focus script, loaded once so setup calls run in-process."""
    return load_skill_script("eagle-vision", "focus.py")


@dataclass
class Project:
    """A target repo, a plan dir and a skill dir built in a temp dir."""

    root: Path
    env: dict[str, str]

    @property
    def repo(self) -> Path:
        """The target repo's main checkout."""
        return self.root / "repo"

    @property
    def plan(self) -> Path:
        """The plan dir."""
        return self.repo / "plan"

    @property
    def skill(self) -> Path:
        """The skill dir holding the focus wrapper."""
        return self.root / "skill"

    def worktree(self, name: str) -> Path:
        """The default checkout path of a worktree."""
        return self.root / "repo-ev" / name

    def git(self, *args: str, cwd: Path | None = None) -> str:
        """Run git in the repo (or cwd) and return its stripped output."""
        return subprocess.run(
            ["git", *args],
            cwd=cwd or self.repo,
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def focus(self, *args: str) -> str:
        """Run a focus command on the plan in this process, returning its stdout."""
        command, *rest = args
        focus = _focus_module()
        parsed = focus.build_parser().parse_args([command, str(self.plan), *rest])
        stdout = io.StringIO()
        with mock.patch.dict(os.environ, self.env), redirect_stdout(stdout):
            focus.run_command(parsed)
        return stdout.getvalue()

    def add_node(
        self,
        name: str,
        scope: list[str] | None = None,
        depends: list[str] | None = None,
    ) -> None:
        """Add a node whose test command selects its test file once that says ok."""
        self.focus(
            "add",
            name,
            "--scope",
            *(scope or [f"tests/test_{name}.py", f"src/{name}.txt"]),
        )
        if depends:
            self.focus("link", name, "--depends", *depends)
        self.focus("set-test", name, f"grep -q ok tests/test_{name}.py")

    def commit_on_checkout(self, subject: str, files: dict[str, str]) -> None:
        """Commit files straight onto the repo's checked-out branch."""
        for rel, content in files.items():
            (self.repo / rel).write_text(content)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", subject)

    def build_sh(self, text: str) -> None:
        """Write the plan's build.sh."""
        (self.plan / "build.sh").write_text(text)

    def run(
        self, scenario: dict[str, Any] | None = None, **args: Any
    ) -> dict[str, Any]:
        """Run the workflow script in the harness, returning its JSON output."""
        config = self.root / "config.json"
        config.write_text(
            json.dumps(
                {
                    "script": str(_SKILL / "flows" / "build-plan.js"),
                    "args": {
                        key: value
                        for key, value in {
                            "plan": str(self.plan),
                            "skill": str(self.skill),
                            "scripts": str(ev_scripts(self.root)),
                            "from": args.get("wave", 1),
                            "to": args.get("wave", 1),
                            "stamp": "t1",
                            **args,
                        }.items()
                        if value is not None
                    },
                    "scenario": scenario or {},
                }
            )
        )
        done = subprocess.run(
            ["node", str(_HARNESS), str(config)],
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        )
        output: dict[str, Any] = json.loads(done.stdout)
        assert output["errors"] == []
        return output


def merged(out: dict[str, Any]) -> list[str]:
    """The node ids the last land-wave call was told were merged."""
    land = [w for w in out["workflows"] if w["script"] == "land-wave.js"]
    ids: list[str] = land[-1]["args"]["merged"] if land else []
    return ids


_GIT_ENV = GIT_TEST_IDENTITY | {
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "core.fsync",
    "GIT_CONFIG_VALUE_0": "none",
}
_POLL_SECONDS = 0.02
_IDLE_SAMPLE = "0 0 0 0 0 20"


@pytest.fixture(scope="session")
def fast_bin_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A bin dir with a quick `sleep` and an instant `iostat`, so the scripts' waits and CPU sampling return promptly."""
    real_sleep = shutil.which("sleep")
    bin_dir = tmp_path_factory.mktemp("bin")
    shims = {
        "sleep": f"exec {real_sleep} {_POLL_SECONDS}",
        "iostat": f"echo '{_IDLE_SAMPLE}'",
    }
    for name, body in shims.items():
        (bin_dir / name).write_text(f"#!/bin/sh\n{body}\n")
        (bin_dir / name).chmod(0o755)
    return bin_dir


@pytest.fixture(scope="session")
def template_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A repo on main with one lint finding and an untracked empty plan with a Checks entry."""
    root = tmp_path_factory.mktemp("template").resolve()
    proj = Project(root, git_environ() | _GIT_ENV)
    (root / "repo" / "src").mkdir(parents=True)
    proj.git("init", "-q", "-b", "main")
    (proj.repo / ".git" / "info" / "exclude").write_text("/plan/\n")
    (proj.repo / "src" / "old.txt").write_text("a\nLINT old\n")
    proj.git("add", "-A")
    proj.git("commit", "-q", "-m", "initial")
    proj.focus("init")
    plan_file = proj.plan / "PLAN.md"
    plan_file.write_text(
        plan_file.read_text().replace("## Checks\n", "## Checks\n\n- true\n", 1)
    )
    return root


@pytest.fixture
def project(tmp_path: Path, template_root: Path, fast_bin_dir: Path) -> Project:
    """A fresh copy of the template repo and plan."""
    root = tmp_path.resolve()
    shutil.copytree(template_root, root, symlinks=True, dirs_exist_ok=True)
    env = git_environ() | _GIT_ENV
    env["PATH"] = f"{fast_bin_dir}{os.pathsep}{env['PATH']}"
    return Project(root, env)


_SHA = "a" * 40
_STUBBED_LABELS = ("scout", "probe", "testscheck1", "checks", "cleanup-probes")


@pytest.fixture
def bare(tmp_path: Path) -> Project:
    """A project of paths only: no repo, plan or skill on disk, for runs whose shell is scripted."""
    return Project(tmp_path.resolve(), git_environ())


def test_project_git_ignores_a_git_dir_inherited_from_the_caller(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A GIT_DIR in the test process never steers the git run in a project repo."""
    decoy_config, before = point_git_at_decoy(tmp_path, monkeypatch)
    proj = Project(tmp_path.resolve() / "proj", git_environ() | _GIT_ENV)
    proj.repo.mkdir(parents=True)
    proj.git("init", "-q")
    proj.git("config", "core.bare", "true")
    assert (proj.repo / ".git" / "config").is_file()
    assert decoy_config.read_text() == before


def seed_lint_baseline(project: Project, target: str) -> None:
    """Record the clean lint baseline the stubbed probe would have left for the repo at `target`."""
    fingerprint = subprocess.run(
        ["git", "hash-object", "--stdin"],
        input=f". {project.git('rev-parse', target)}\n",
        env=project.env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    baseline = Path(f"/tmp/eagle-vision{project.plan}/lint-base")
    baseline.mkdir(parents=True)
    (baseline / f"{fingerprint}.rc").write_text("0\n")
    (baseline / f"{fingerprint}.txt").write_text("")


def scripted_shell(
    project: Project,
    *nodes: str,
    wave: int = 1,
    earlier: tuple[str, ...] = (),
    last: bool = True,
    **replies: list[str],
) -> dict[str, Any]:
    """Marker lines the runner scripts of a green wave print, with `replies` overriding by label."""
    logs = f"{project.root}/logs"
    names = {node: f"ev{wave}-{node}" for node in nodes}
    shell = {
        "scout": [
            *(f"PRE_OK {node}" for node in earlier),
            *(f"NODE {node} ready todo" for node in nodes),
            "SCOUT_CPUS 8",
            "SCOUT_DIRS .",
            *(["SCOUT_LAST"] if last else []),
            "SCOUT_END",
        ],
        "probe": ["GATE_EXIT 0"],
        "testscheck1": ["TESTS_COLLECTED"],
        "gate1": [f"GATE_PASS {_SHA}"],
        "merge1": [
            "MERGE_TARGET main",
            *(f"MERGED {node} {_SHA}" for node in nodes),
            "MERGE_STEP join",
            "MERGE_STEP pkg-.",
        ],
        "checks": [
            f"CHECK_OK workspace {logs}/wave.log",
            f"CHECK_OK . {logs}/root.log",
        ],
        "cleanup": [
            *(f"REMOVE {name}" for name in names.values()),
            *(f"CLEANUP_STEP {name}" for name in names.values()),
        ],
        "triage": [],
        "cleanup-probes": ["REMOVE ev-probe", "CLEANUP_STEP ev-probe"],
        **{
            f"setup:{node}": [
                f"ROW {name} . {project.root}/repo-ev/{name} ev/{name} {_SHA} {_SHA} 0 0"
            ]
            for node, name in names.items()
        },
    }
    return {"shell": shell | replies}


_NODE_STEPS = ("gate", "review", "reopen", "fix")


def _findings(text: str) -> dict[str, Any]:
    """A reviewer reply with one finding."""
    return {
        "verdict": "findings",
        "findings": [{"severity": 2, "path": "src/alpha.txt:1", "text": text}],
    }


def _hooks_output(project: Project, script: str) -> list[str]:
    """Run `script` in bash after the build hooks, returning its lines."""
    env = {**project.env, "EV_PLAN": str(project.plan), "EV_ROOT": str(project.root)}
    return subprocess.run(
        ["bash", "-c", f'. "{_SKILL}/hooks.sh"; {script}'],
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()


class TestBuildWave:
    """Tests for one wave of the generic build workflow."""

    def test_ready_node_lands_on_the_build_sh_target_and_one_overlapping_the_moved_target_escalates(
        self, project: Project
    ) -> None:
        project.add_node("alpha")
        project.add_node("beta", ["tests/test_beta.py", "src/old.txt"])
        project.focus("join")
        project.git("branch", "release")
        project.git("checkout", "-q", "release")
        project.build_sh(
            'EV_TARGET=release\nev_subject() { echo "chore: custom $1"; }\n'
        )
        project.git(
            "worktree",
            "add",
            "-q",
            "-b",
            "ev/ev1-beta",
            str(project.worktree("ev1-beta")),
        )
        (project.worktree("ev1-beta") / "src" / "old.txt").write_text("node change\n")
        project.commit_on_checkout("unrelated", {"other.txt": "other\n"})
        project.commit_on_checkout("main change", {"src/old.txt": "main change\n"})
        main_tip = project.git("rev-parse", "main")
        seed_lint_baseline(project, "release")
        stubbed = scripted_shell(project, "alpha", "beta")["shell"]
        out = project.run(
            {"stub": {k: stubbed[k] for k in _STUBBED_LABELS}}, skill=str(_SKILL)
        )
        (escalation,) = out["result"]["escalations"]
        assert "local changes overlap release" in escalation["reason"]
        assert project.git("log", "--format=%s", "-4", "release").splitlines() == [
            "chore: custom alpha",
            "main change",
            "unrelated",
            "initial",
        ]
        assert project.git("show", "release:src/old.txt") == "main change"
        assert project.git("rev-parse", "main") == main_tip
        assert (project.plan / "nodes" / "done" / "alpha.md").exists()
        assert not project.worktree("ev1-alpha").exists()

    def test_node_whose_worktree_overlaps_the_moved_target_escalates_and_the_other_node_lands(
        self, bare: Project
    ) -> None:
        shell = scripted_shell(bare, "alpha", "beta")
        shell["shell"] |= {
            "merge1": [
                "MERGE_TARGET release",
                f"MERGED alpha {_SHA}",
                "MERGE_STEP join",
                "MERGE_STEP pkg-.",
            ],
            "setup:beta": [
                "SYNC_FAIL . local changes overlap release",
                f"ROW ev1-beta . {bare.root}/repo-ev/ev1-beta ev/ev1-beta {_SHA} {_SHA} 1 0",
            ],
        }
        out = bare.run(shell)
        assert "error" not in out
        (escalation,) = out["result"]["escalations"]
        assert escalation["what"] == "beta"
        assert "local changes overlap release" in escalation["reason"]
        assert merged(out) == ["alpha"]
        assert out["result"]["stop"] == "escalation"
        labels = [c["label"] for c in out["calls"]]
        assert not [
            label
            for label in labels
            if label.endswith(":beta") and not label.startswith("setup")
        ]

    def test_a_join_warning_alone_does_not_escalate_the_wave(
        self, project: Project
    ) -> None:
        project.add_node("alpha")
        project.add_node("later", depends=["alpha"])
        project.focus("join")
        seed_lint_baseline(project, "main")
        stubbed = scripted_shell(project, "alpha")["shell"]
        out = project.run(
            {"stub": {k: stubbed[k] for k in _STUBBED_LABELS}}, skill=str(_SKILL)
        )
        assert out["result"]["escalations"] == []
        assert merged(out) == ["alpha"]

    def test_a_join_that_changes_the_plan_escalates_the_wave(
        self, project: Project
    ) -> None:
        project.add_node("alpha")
        project.focus("add", "beta", "--inputs", "Thing")
        project.focus("add", "gamma", "--outputs", "Thing")
        seed_lint_baseline(project, "main")
        stubbed = scripted_shell(project, "alpha")["shell"]
        out = project.run(
            {"stub": {k: stubbed[k] for k in _STUBBED_LABELS}}, skill=str(_SKILL)
        )
        escalation = out["result"]["escalations"][0]
        assert "focus.py join changed the plan" in escalation["reason"]

    def test_default_target_is_main_and_default_subject_is_a_conventional_commit(
        self, bare: Project
    ) -> None:
        subjects = _hooks_output(
            bare,
            'echo "$EV_TARGET"; ev_subject alpha; ev_subject fix-x; ev_subject pkg/fix-y; ev_subject pkg/z',
        )
        assert subjects == [
            "main",
            "feat: alpha",
            "fix: fix-x",
            "fix(pkg): fix-y",
            "feat(pkg): z",
        ]

    def test_node_subject_is_the_stored_subject_else_the_ev_subject_fallback(
        self, bare: Project
    ) -> None:
        for stage, name, subject in (
            ("", "ui/alpha", "feat(ui): add alpha, beta"),
            ("done", "pkg/gamma", "fix(pkg): gamma: again"),
        ):
            node, _, slug = name.rpartition("/")
            path = bare.plan / node / "nodes" / stage / f"{slug}.md"
            path.parent.mkdir(parents=True)
            path.write_text(f"---\nsubject: {subject}\n---\n# {slug}\n")
            (bare.plan / node / "PLAN.md").touch()
        bare.build_sh('ev_subject() { echo "chore: custom $1"; }\n')
        subjects = _hooks_output(
            bare,
            "ev_node_subject ui/alpha; ev_node_subject pkg/gamma; ev_node_subject delta; ev_node_subject pkg/fix-y",
        )
        assert subjects == [
            "feat(ui): add alpha, beta",
            "fix(pkg): gamma: again",
            "chore: custom delta",
            "chore: custom pkg/fix-y",
        ]

    def test_gate_failures_escalate_the_node_and_merge_nothing(
        self, bare: Project
    ) -> None:
        failure = [
            "GATE_FAIL lint: new findings /logs/alpha-lint.new",
            "GATE_DETAIL src/alpha.txt: LINT fresh",
        ]
        out = bare.run(
            scripted_shell(bare, "alpha", gate1=failure, gate2=failure, gate3=failure)
        )
        assert "error" not in out
        (escalation,) = out["result"]["escalations"]
        assert escalation["what"] == "alpha"
        assert "LINT fresh" in escalation["reason"]
        assert escalation["log"] == "/logs/alpha-lint.new"
        assert not [c for c in out["calls"] if c["label"].startswith("merge")]
        (wave,) = [
            w["result"] for w in out["workflows"] if w["script"] == "build-wave.js"
        ]
        assert wave["failed"] == ["alpha"]

    @pytest.mark.parametrize(
        ("state", "row", "escalation"),
        [
            ("done", f"ROW alpha . /wt ev/ev1-alpha {_SHA} {_SHA} 1 0", None),
            ("done", f"ROW alpha . /wt ev/ev1-alpha {_SHA} {_SHA} 1 2", "still dirty"),
            ("done", f"ROW alpha . /wt ev/ev1-alpha {_SHA} {_SHA} 0 0", "no commit"),
            ("todo", "NO_WORKTREE ev1-alpha", "worktree missing"),
            ("done", "NO_WORKTREE ev1-alpha", None),
        ],
    )
    def test_resume_merges_a_done_node_without_rebuilding_it(
        self, bare: Project, state: str, row: str, escalation: str | None
    ) -> None:
        shell = scripted_shell(bare, "alpha")
        shell["shell"] |= {
            "scout": [f"NODE alpha ready {state}", "SCOUT_END"],
            "resume:alpha": [row],
        }
        out = bare.run(shell, resume=True)
        assert "error" not in out
        labels = [c["label"].split(":")[0] for c in out["calls"]]
        assert not {"setup", "tests1", "impl"} & set(labels)
        landed = escalation is None and "ROW" in row
        assert {"gate1", "merge1"} <= set(labels) if landed else "merge1" not in labels
        reasons = [e["reason"] for e in out["result"]["escalations"]]
        assert (not reasons) if escalation is None else (escalation in reasons[0])

    def test_failed_probe_escalates_every_node_of_the_dir_without_merging(
        self, bare: Project
    ) -> None:
        out = bare.run(
            scripted_shell(
                bare, "alpha", "beta", probe=["GATE_FAIL build failed /logs/probe.log"]
            )
        )
        assert "error" not in out
        assert {e["what"] for e in out["result"]["escalations"]} == {"alpha", "beta"}
        assert all(
            "feasibility probe failed" in e["reason"]
            for e in out["result"]["escalations"]
        )
        assert not [c for c in out["calls"] if c["label"].startswith("merge")]
        (wave,) = [
            w["result"] for w in out["workflows"] if w["script"] == "build-wave.js"
        ]
        assert wave["failed"] == []

    @pytest.mark.parametrize(
        ("gate", "reason"),
        [
            (["GATE_STATE no lint baseline"], "gate state: no lint baseline"),
            (["noise"], "gate printed no GATE_PASS"),
        ],
    )
    def test_a_gate_state_or_a_markerless_gate_escalates_without_counting_it_failed(
        self, bare: Project, gate: list[str], reason: str
    ) -> None:
        out = bare.run(scripted_shell(bare, "alpha", gate1=gate))
        assert "error" not in out
        (escalation,) = out["result"]["escalations"]
        assert escalation["reason"].startswith(reason)
        (wave,) = [
            w["result"] for w in out["workflows"] if w["script"] == "build-wave.js"
        ]
        assert wave["failed"] == []

    def test_a_wave_of_only_not_ready_nodes_lists_them_without_an_escalation(
        self, bare: Project
    ) -> None:
        shell = scripted_shell(bare, "alpha")
        shell["shell"]["scout"] = [
            "NODE alpha notready todo",
            "SCOUT_LAST",
            "SCOUT_END",
        ]
        out = bare.run(shell)
        assert "error" not in out
        assert out["result"]["notReady"] == ["alpha"]
        assert out["result"]["escalations"] == []

    def test_plan_defect_triage_escalates_and_blocks_the_next_wave(
        self, bare: Project
    ) -> None:
        defect = {
            "dir": "workspace",
            "test": "build",
            "kind": "plan-defect",
            "laterNode": "beta",
            "fix": "beta Scope",
        }
        shell = scripted_shell(
            bare,
            "alpha",
            checks=[
                "CHECK_FAIL workspace /logs/wave.log",
                "CHECK_OK . /logs/root.log",
            ],
            triage=["TRIAGE_UNMAPPED workspace build"],
        )
        out = bare.run(shell | {"triage": {"failures": [defect]}})
        assert "error" not in out
        (escalation,) = out["result"]["escalations"]
        assert escalation["what"] == "beta"
        assert "plan-defect" in escalation["reason"]
        assert out["result"]["stop"] == "escalation"

    def test_lint_gap_triage_escalates_to_the_lead_with_the_fix(
        self, bare: Project
    ) -> None:
        gap = {
            "dir": ".",
            "test": "line-length",
            "kind": "lint-gap",
            "node": "alpha",
            "fix": "src/a.py:3 wrap the line, add ruff to ev_lint",
        }
        shell = scripted_shell(
            bare,
            "alpha",
            checks=[
                "CHECK_OK workspace /logs/wave.log",
                "CHECK_FAIL . /logs/root.log",
            ],
            triage=["TRIAGE_UNMAPPED . line-length"],
        )
        out = bare.run(shell | {"triage": {"failures": [gap]}})
        assert "error" not in out
        (triage,) = [c for c in out["calls"] if c["label"].startswith("triage-")]
        assert "- lint-gap: " in triage["prompt"]
        assert out["result"]["escalations"] == [
            {
                "what": "alpha",
                "reason": f"lint-gap in . line-length: {gap['fix']}",
            }
        ]
        assert out["result"]["stop"] == "escalation"

    def test_probe_worktree_lives_until_the_last_wave_finishes(
        self, bare: Project
    ) -> None:
        first = bare.run(scripted_shell(bare, "alpha", last=False))
        assert "error" not in first
        assert first["result"]["escalations"] == []
        assert not [
            c for c in first["calls"] if c["label"].startswith("cleanup-probes")
        ]
        second = bare.run(
            scripted_shell(bare, "beta", wave=2, earlier=("alpha",)),
            wave=2,
            stamp="t2",
        )
        assert "error" not in second
        assert second["result"]["escalations"] == []
        (cleanup,) = [
            c for c in second["calls"] if c["label"].startswith("cleanup-probes")
        ]
        assert f'cleanup "{bare.plan}" . ' in cleanup["prompt"]
        assert "--probes" in cleanup["prompt"]

    @pytest.mark.parametrize("missing", ["plan", "skill", "stamp"])
    def test_missing_plan_skill_or_stamp_throws(
        self, bare: Project, missing: str
    ) -> None:
        out = bare.run(**{missing: None})
        assert "args must be" in out["error"]

    def test_tests_the_command_does_not_select_get_one_more_attempt_then_escalate(
        self, bare: Project
    ) -> None:
        shell = scripted_shell(
            bare,
            "alpha",
            testscheck1=["TESTS_EMPTY /logs/tests-1-collect.log"],
            testscheck2=["TESTS_EMPTY /logs/tests-2-collect.log"],
        )
        out = bare.run(shell | {"tests": {"alpha": {"files": {}}}})
        assert "error" not in out
        writers = [
            c
            for c in out["calls"]
            if c["label"].startswith("tests")
            and not c["label"].startswith("testscheck")
        ]
        assert len(writers) == 2
        assert "/logs/tests-1-collect.log" in writers[1]["prompt"]
        (escalation,) = out["result"]["escalations"]
        assert escalation["what"] == "alpha"
        assert not [c for c in out["calls"] if c["label"].startswith("impl")]

    def test_tests_outside_the_node_scope_get_one_more_attempt_then_escalate(
        self, bare: Project
    ) -> None:
        shell = scripted_shell(
            bare,
            "alpha",
            testscheck1=["TESTS_OUTSIDE_SCOPE shared/test_one.py"],
            testscheck2=["TESTS_OUTSIDE_SCOPE shared/test_one.py"],
        )
        out = bare.run(shell | {"tests": {"alpha": {"files": {}}}})
        assert "error" not in out
        writers = [
            c
            for c in out["calls"]
            if c["label"].startswith("tests")
            and not c["label"].startswith("testscheck")
        ]
        assert len(writers) == 2
        assert "shared/test_one.py" in writers[1]["prompt"]
        (escalation,) = out["result"]["escalations"]
        assert "outside the node's Scope" in escalation["reason"]
        assert not [c for c in out["calls"] if c["label"].startswith("impl")]

    def test_the_runner_line_makes_the_logs_dir_before_entering_a_missing_state_dir(
        self, bare: Project
    ) -> None:
        plan = bare.root / "plan"
        out = bare.run(scripted_shell(bare, "alpha"), plan=str(plan))
        scout = next(c["prompt"] for c in out["calls"] if c["label"] == "scout:wave-1")
        assert_runner_line_makes_state_dir(scout, plan)

    def test_probe_tests_gate_and_checks_run_the_focus_subcommands(
        self, bare: Project
    ) -> None:
        out = bare.run(scripted_shell(bare, "alpha"))
        prompts = {c["label"]: c["prompt"] for c in out["calls"]}
        focus, plan = 'focus.py" ', f'"{bare.plan}"'
        base = "--wave 1 --stamp t1"
        commands = {
            "probe:.": f"{focus}probe {plan} . {base}",
            "testscheck1:alpha": f"{focus}tests {plan} alpha {base} --attempt 1",
            "gate1:alpha": f"{focus}gate {plan} alpha {base} --attempt 1",
            "checks:wave-1": f"{focus}checks {plan} wave-build {base} --touched .",
        }
        for label, command in commands.items():
            assert command in prompts[label], label
            assert "case " not in prompts[label], label
            assert ".sh" not in prompts[label], label
        assert (
            f"{focus}checks {plan} cw-. {base} --touched ." in prompts["checks:wave-1"]
        )

    def test_implementers_and_fixers_run_the_node_lint(self, bare: Project) -> None:
        scenario = scripted_shell(
            bare,
            "alpha",
            gate1=["GATE_FAIL build failed /logs/build.log"],
            gate2=[f"GATE_PASS {_SHA}"],
        )
        prompts = {c["label"]: c["prompt"] for c in bare.run(scenario)["calls"]}
        lint = f'focus.py" lint "{bare.plan}" alpha --wave 1 --stamp t1'
        for label in ("impl:alpha", "fix1:alpha"):
            assert lint in prompts[label], label

    def test_fixers_run_in_the_build_slot_for_two_rounds_with_the_node_test_allowed(
        self, bare: Project
    ) -> None:
        failure = ["GATE_FAIL build failed /logs/build.log"]
        scenario = scripted_shell(
            bare,
            "alpha",
            "beta",
            gate1=failure,
            gate2=failure,
            gate3=[f"GATE_PASS {_SHA}"],
        )
        scout = scenario["shell"]["scout"]
        scout[scout.index("SCOUT_CPUS 8")] = "SCOUT_CPUS 3"
        out = bare.run(scenario)
        calls = out["calls"]
        assert sorted(c["label"] for c in calls if c["label"].startswith("fix")) == [
            "fix1:alpha",
            "fix1:beta",
            "fix2:alpha",
            "fix2:beta",
        ]
        slot = ("gate", "fix", "testscheck", "probe")
        for call in calls:
            if call["label"].startswith(slot):
                assert not [o for o in call["overlaps"] if o.startswith(slot)]
        allowance = "the node's own test command"
        for call in calls:
            if call["label"].startswith(("fix", "impl")):
                assert (allowance in call["prompt"]) == call["label"].startswith("fix")

    def test_review_findings_reopen_the_node_and_send_a_fixer_then_a_clean_review_passes(
        self, bare: Project
    ) -> None:
        scenario = scripted_shell(
            bare, "alpha", reopen1=["reopen alpha"], gate2=[f"GATE_PASS {_SHA}"]
        )
        scenario["review"] = {
            "review1:alpha": _findings("bug X"),
        }
        out = bare.run(scenario)
        calls = [c for c in out["calls"] if c["label"].endswith(":alpha")]
        assert [c["label"] for c in calls if c["label"].startswith(_NODE_STEPS)] == [
            "gate1:alpha",
            "review1:alpha",
            "reopen1:alpha",
            "fix1:alpha",
            "gate2:alpha",
            "review2:alpha",
        ]
        prompts = {c["label"]: c["prompt"] for c in calls}
        assert "bug X" in prompts["fix1:alpha"]
        assert "bug X" in prompts["review2:alpha"]
        assert merged(out) == ["alpha"]

    def test_findings_after_two_fix_rounds_fail_the_node_and_the_reviewer_model_differs_from_every_writer(
        self, bare: Project
    ) -> None:
        scenario = scripted_shell(
            bare,
            "alpha",
            reopen1=["reopen alpha"],
            reopen2=["reopen alpha"],
            gate2=[f"GATE_PASS {_SHA}"],
            gate3=[f"GATE_PASS {_SHA}"],
        )
        scenario["review"] = {f"review{n}:alpha": _findings("bug X") for n in (1, 2, 3)}
        out = bare.run(scenario)
        (escalation,) = out["result"]["escalations"]
        assert escalation["reason"].startswith(
            "review still failing after 2 fix rounds"
        )
        models = {
            kind: {
                c["agentType"].split("-")[1]
                for c in out["calls"]
                if c["label"].startswith(prefixes)
            }
            for kind, prefixes in (
                ("review", ("review",)),
                ("writer", ("tests", "impl", "fix")),
            )
        }
        assert models["review"]
        assert not models["review"] & models["writer"]

    def test_gate_refusal_after_failed_rounds_escalates_without_another_fix(
        self, bare: Project
    ) -> None:
        refusal = ["GATE_ESCALATE alpha failed 2 rounds: stop"]
        failure = ["GATE_FAIL build failed /logs/alpha-build.log"]
        out = bare.run(scripted_shell(bare, "alpha", gate1=failure, gate2=refusal))
        (escalation,) = out["result"]["escalations"]
        assert "failed 2 rounds" in escalation["reason"]
        assert [c["label"] for c in out["calls"] if c["label"].startswith("fix")] == [
            "fix1:alpha"
        ]
