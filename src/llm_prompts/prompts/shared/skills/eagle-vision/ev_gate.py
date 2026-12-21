"""The steps of the gate, probe and tests of an eagle-vision node."""

from __future__ import annotations

from pathlib import Path
import re
import shutil
from typing import TYPE_CHECKING

from ev_run import ERR_RE, OUTSIDE_EXIT, HaltError, Run, run_logged

if TYPE_CHECKING:
    from collections.abc import Callable

MAX_ROUNDS = {"GATE": 3, "TESTS": 2}
EXITED_RE = re.compile(rf"{ERR_RE.pattern}| exited [0-9]+$")
TEST_PATH_RE = re.compile(
    r"[ /](tests?|tst|__tests__)/|[ /]test_[^/ ]+[.]py|_test[.](py|go)$|[.](test|spec)[.][jt]sx?$"
)
LINE_COL_RE = re.compile(r":[0-9]+(:[0-9]+)?:")
DIFF_LINE_RE = re.compile(r"^[-+][^-+]")
ANY_LINE_RE = re.compile(r"")
NO_COMMIT = "-"
UNBUILT_RE = re.compile(r"ModuleNotFoundError|ImportError|Cannot find module")
STEPS = {
    "GATE": ["sync", "deps", "build", "format", "lint", "quality", "check", "commit"],
    "PROBE": ["add", "sync", "deps", "setup", "build", "smoke", "baseline"],
    "TESTS": ["files", "build", "collect"],
}
OWN_CHECKOUT = ("add", "sync")


def worktree_add(run: Run) -> None:
    """Create the worktree."""
    if run.hook("ev_worktree_add", Path(f"{run.stem}-add.log")).returncode:
        raise run.state("worktree add failed")


def sync(run: Run) -> None:
    """Fast-forward the worktree to the target."""
    fail = next(
        (
            x
            for x in run.hook("ev_sync").stdout.splitlines()
            if x.startswith("SYNC_FAIL")
        ),
        "",
    )
    if fail:
        raise run.state(fail)


def deps(run: Run) -> None:
    """Install the dependencies when the checkouts changed since the last install."""
    marker, log = run.root / f"{run.name}.deps", Path(f"{run.stem}-deps.log")
    if marker.exists() and marker.read_text().strip() == run.fingerprint:
        return
    if run.hook("ev_deps", log).returncode:
        raise run.state(f"dependencies failed {log}")
    marker.write_text(f"{run.fingerprint}\n")


def setup(run: Run) -> None:
    """Run the build's setup."""
    log = Path(f"{run.stem}-setup.log")
    if run.hook("ev_setup", log).returncode:
        raise run.failed("setup failed", log)


def build(run: Run) -> None:
    """Mark the node built, then build it."""
    log = Path(f"{run.stem}-build.log")
    if (
        run.node_id
        and (run.node_file().exists() or run.node_file("building").exists())
        and run.focus("built", str(run.plan), run.node_id)
    ):
        raise run.state("focus.py built failed")
    if run.hook("ev_build", log).returncode:
        run.fail_node("build failed")
        raise run.failed("build failed", log)


def smoke(run: Run) -> None:
    """Smoke-test the probe."""
    log = Path(f"{run.stem}-smoke.log")
    if run.hook("ev_smoke", log).returncode:
        raise run.failed("smoke failed", log)


def checkouts(run: Run) -> list[Path]:
    """The node's checkout paths, its own first."""
    return [
        Path(line.split(" ", 1)[1])
        for line in run.value('ev_worktree_paths "$@"', run.name, run.dir).splitlines()
    ]


def test_record(run: Run) -> tuple[str, list[str]]:
    """The test commit and test files recorded by the tests check."""
    record = run.root / f"{run.name}.tests"
    commit, *files = (record.read_text().split() if record.exists() else []) or [""]
    return commit, files


def changed_files(run: Run) -> list[str]:
    """The existing files of the node's checkout changed since the target, without committed test files."""
    pkg = run.checkout()
    commit, tests = test_record(run)
    frozen = set(tests) if commit not in {"", NO_COMMIT} else set()
    names = {
        *run.git(
            "diff", "--name-only", run.git("merge-base", run.target, "HEAD")
        ).splitlines(),
        *run.git("ls-files", "--others", "--exclude-standard").splitlines(),
    }
    return sorted(x for x in names if x and x not in frozen and (pkg / x).is_file())


def keep_stage(_reason: str) -> None:
    """Leave the node's stage alone."""


def new_format(run: Run, on_fail: Callable[[str], None]) -> None:
    """Run the format hook on the node's changed files."""
    files = changed_files(run)
    log = Path(f"{run.stem}-format.log")
    if (
        files
        and run.bash('ev_format "$@"', run.name, run.dir, *files, log=log).returncode
    ):
        on_fail("format failed")
        raise run.failed("format failed", log)


def fix_format(run: Run) -> None:
    """Fix and format the node's changed files, unless the node is done."""
    if not run.node_file("done").exists():
        new_format(run, run.fail_node)


def lint_findings(run: Run, raw: Path) -> list[str]:
    """The sorted, unique findings of a raw lint log, without checkout paths or positions."""
    paths = [f"{p}/" for p in checkouts(run)]
    finding = re.compile(run.value('printf %s "$EV_LINT_RE"'))
    lines = [
        re.sub("|".join(map(re.escape, paths)), "", x)
        for x in raw.read_text(errors="replace").splitlines()
        if finding.search(x)
    ]
    return sorted({LINE_COL_RE.sub(":", x, count=1) for x in lines})


def lint_base(run: Run) -> tuple[Path, Path]:
    """The files holding the findings and the exit code of the lint baseline."""
    base = run.root / "lint-base"
    base.mkdir(parents=True, exist_ok=True)
    return base / f"{run.fingerprint}.txt", base / f"{run.fingerprint}.rc"


def lint_raw(run: Run, raw: Path) -> int:
    """Run the lint hook into raw, with each checkout's new files intent-to-add, returning its exit code."""
    for path in checkouts(run):
        if run_logged(["git", "add", "-N", "."], cwd=path).returncode:
            raise run.state(f"git add -N failed in {path}")
    return run.hook("ev_lint", raw).returncode


def baseline(run: Run) -> None:
    """Record the lint findings of the target, once per target."""
    found, code = lint_base(run)
    if code.exists():
        return
    raw = Path(f"{run.stem}-lint.raw")
    exit_code = lint_raw(run, raw)
    found.write_text("".join(f"{x}\n" for x in lint_findings(run, raw)))
    code.write_text(f"{exit_code}\n")


def new_lint(run: Run, on_fail: Callable[[str], None]) -> None:
    """Fail on lint findings that the baseline lacks, calling on_fail with each reason."""
    found, code = lint_base(run)
    if not code.exists():
        raise run.state(f"no lint baseline for {code.stem}")
    raw, new = Path(f"{run.stem}-lint.raw"), Path(f"{run.stem}-lint.new")
    exit_code = lint_raw(run, raw)
    added = sorted(set(lint_findings(run, raw)) - set(found.read_text().splitlines()))
    new.write_text("".join(f"{x}\n" for x in added))
    if added:
        on_fail("lint: new findings")
        raise run.failed("lint: new findings", new, ANY_LINE_RE)
    if exit_code and int(code.read_text()) == 0:
        on_fail("lint exited non-zero, baseline 0")
        raise run.failed(f"lint exited {exit_code}, baseline 0", raw)


def lint(run: Run) -> None:
    """Fail on lint findings that the baseline lacks."""
    if not run.node_file("done").exists():
        new_lint(run, run.fail_node)


def lint_only(run: Run) -> None:
    """Install the dependencies, then fail on lint findings the baseline lacks, leaving the node's stage alone."""
    deps(run)
    new_format(run, keep_stage)
    new_lint(run, keep_stage)


def quality_skip() -> str:
    """Why the quality step cannot run, or an empty string when it can."""
    if not shutil.which("fai-prompts"):
        return "no fai-prompts on PATH"
    if run_logged(["fai-prompts", "quality-check", "--help"]).returncode:
        return "installed fai-prompts has no quality-check"
    return ""


def quality(run: Run) -> None:
    """Fail on the push guard's code-quality findings in the node's changes."""
    if run.node_file("done").exists():
        return
    skip = quality_skip()
    if skip:
        print(f"{run.prefix}_NOTE quality: skipped, {skip}")
        return
    log = Path(f"{run.stem}-quality.log")
    if run_logged(
        ["fai-prompts", "quality-check", "--base", run.target], log, cwd=run.checkout()
    ).returncode:
        run.fail_node("quality: findings")
        raise run.failed("quality: findings", log, ANY_LINE_RE)


def lost_test(run: Run, pkg: Path, file: str) -> bool:
    """Whether a recorded test file is gone, or equals the target's."""
    if not (pkg / file).exists():
        return True
    in_target = run.git("ls-tree", "--name-only", run.target, "--", file)
    return bool(in_target) and not run.git("diff", run.target, "--", file)


def check(run: Run) -> None:
    """Fail on tests changed since their commit, then run the node's test and the plan's Checks."""
    if run.node_file("done").exists():
        return
    pkg = run.checkout()
    commit, files = test_record(run)
    diff = Path(f"{run.stem}-tests.diff")
    if files and commit == NO_COMMIT:
        lost = [x for x in files if lost_test(run, pkg, x)]
        diff.write_text("".join(f"{x}\n" for x in lost))
        if lost:
            raise run.failed(
                "tests removed or reverted since tests check, escalate",
                diff,
                ANY_LINE_RE,
            )
    elif files:
        diff.write_text(run.git("diff", commit, "--", *files))
        if diff.read_text():
            raise run.failed(
                f"tests changed since test commit {commit}, escalate",
                diff,
                DIFF_LINE_RE,
            )
    log = Path(f"{run.stem}-check.log")
    code = run.focus(
        "check",
        str(run.plan),
        run.node_id or "",
        *(
            ["--node-only"]
            if run.value('printf %s "$EV_GATE_CHECKS"') == "node"
            else []
        ),
        "--base",
        run.target,
        log=log,
        cwd=pkg,
    )
    if code:
        reason = next(
            (
                x
                for x in log.read_text(errors="replace").splitlines()
                if x.startswith(f"fail {run.slug}: ")
            ),
            "",
        )
        if reason and code == OUTSIDE_EXIT:
            print(
                f"{run.prefix}_ESCALATE {reason}: for each file, undo the node's change to it, or widen the scope with focus.py link {run.plan} {run.node_id} --scope <path>. For a file with an owner, first move it out of the owner's scope with focus.py unlink {run.plan} <owner> --scope <entry>"
            )
            raise HaltError
        raise (
            run.failed(reason, log)
            if reason
            else run.state(
                f"focus.py check exited {code} without failing the node: {log}"
            )
        )
    if not run.node_file("done").exists():
        raise run.state("check exited 0 but the node is not in nodes/done")


def commit(run: Run) -> None:
    """Commit the node's changes with its subject."""
    if not run.node_file("done").exists():
        raise run.state("the node is not in nodes/done")
    run.checkout()
    if run.git("branch", "--show-current") == run.target:
        raise run.state("worktree is on the target branch")
    subject = run.value('ev_node_subject "$@"', run.node_id or "")
    if run.git("status", "--porcelain"):
        run.git("add", "-A")
        fold = (
            run.git("rev-parse", "HEAD") != run.git("rev-parse", run.target)
            and run.git("log", "-1", "--format=%s") == subject
        )
        run.git(
            "commit", "-q", *(["--amend", "--no-edit"] if fold else ["-m", subject])
        )
    elif run.git("rev-parse", "HEAD") == run.git("rev-parse", run.target):
        run.git("commit", "-q", "--allow-empty", "-m", subject)
    if run.git("log", "-1", "--format=%s") != subject:
        raise run.state("HEAD is not the node commit")
    print(f"GATE_PASS {run.git('rev-parse', 'HEAD')}")


def written_tests(run: Run) -> None:
    """Require changed or added test files inside the node's scope, those of the test commit when there is one, and record them."""
    pkg = run.checkout()
    lines = (
        run.git("diff-tree", "--no-commit-id", "--name-only", "-r", run.test_commit)
        if run.test_commit
        else run.git("status", "--porcelain", "-uall")
    )
    files = [
        x.split(maxsplit=1)[-1]
        for x in lines.splitlines()
        if TEST_PATH_RE.search(f" {x}" if run.test_commit else x)
    ]
    if not run.test_commit:
        files = [x for x in files if (pkg / x).exists()]
    if not files:
        print("TESTS_MISSING")
        raise HaltError
    log = Path(f"{run.stem}-scope.log")
    if run.focus("outside", str(run.plan), run.node_id or "", *files, log=log):
        print(f"TESTS_OUTSIDE_SCOPE {log.read_text().strip()}")
        raise HaltError
    (run.root / f"{run.name}.tests").write_text(
        " ".join([run.test_commit or NO_COMMIT, *files]) + "\n"
    )
    print("TESTS_OK")


def build_tests(run: Run) -> None:
    """Build the node so its tests can run."""
    log = Path(f"{run.stem}-build.log")
    if run.hook("ev_build", log).returncode:
        raise run.state(f"build failed {log}")


def collect_tests(run: Run) -> None:
    """Require that the node's test command selects tests, or fails only on imports the node adds."""
    log = Path(f"{run.stem}-collect.log")
    if run.focus(
        "collect", str(run.plan), run.node_id or "", log=log, cwd=run.checkout()
    ) and not UNBUILT_RE.search(log.read_text(errors="replace")):
        print(f"TESTS_EMPTY {log}")
        raise HaltError
    print("TESTS_COLLECTED")


ACTIONS: dict[str, dict[str, Callable[[Run], None]]] = {
    "GATE": {
        "add": worktree_add,
        "sync": sync,
        "deps": deps,
        "setup": setup,
        "build": build,
        "smoke": smoke,
        "baseline": baseline,
        "format": fix_format,
        "lint": lint,
        "quality": quality,
        "check": check,
        "commit": commit,
    },
    "TESTS": {"files": written_tests, "build": build_tests, "collect": collect_tests},
}
