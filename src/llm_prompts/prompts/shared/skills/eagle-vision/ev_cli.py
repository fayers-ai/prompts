"""The gate, probe, tests and checks commands of focus.py."""

from __future__ import annotations

from pathlib import Path
import re
import sys
from typing import TYPE_CHECKING

from ev_gate import ACTIONS, EXITED_RE, MAX_ROUNDS, OWN_CHECKOUT, STEPS, lint_only
from ev_run import MAX_DETAILS, HaltError, Run
from land import (
    merge as land_merge,
    prs,
    wave as land_wave,
)
from verify import briefs, triage

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable


def run_steps(run: Run, step: str | None) -> int:
    """Run one step, or every step with the round cap, returning the exit code."""
    actions = ACTIONS[run.prefix]
    if step and step not in actions:
        print(f"{run.prefix}_STATE unknown step {step}")
        return 1
    cap = MAX_ROUNDS[run.prefix]
    if not step and run.node_id and run.history.count("fail") >= cap:
        print(
            f"{run.prefix}_ESCALATE {run.node_id} failed {cap} rounds: stop and escalate to the lead, do not retry"
        )
        return 1
    steps = (
        [step]
        if step
        else [
            s
            for s in STEPS[run.kind.upper()]
            if not run.worktree or s not in OWN_CHECKOUT
        ]
    )
    try:
        for s in steps:
            actions[s](run)
    except HaltError:
        result = 1
    else:
        result = 0
    if not step:
        run.rounds.write_text(
            "".join(f"{x}\n" for x in [*run.history, "fail" if result else "pass"])
        )
    return result


def run_gate(
    plan: Path,
    node: str,
    wave: int,
    stamp: str,
    tag: str = "",
    step: str | None = None,
    worktree: Path | None = None,
) -> int:
    """Gate a node: sync, install, build, lint, check and commit."""
    return run_steps(
        Run(plan, wave, stamp, "gate", *node_dir(node), worktree, tag), step
    )


def run_lint(plan: Path, node: str, wave: int, stamp: str) -> int:
    """Lint a node against the lint baseline, returning the exit code."""
    try:
        lint_only(Run(plan, wave, stamp, "gate", *node_dir(node), tag="lint"))
    except HaltError:
        return 1
    return 0


def run_probe(
    plan: Path,
    dir_: str,
    wave: int,
    stamp: str,
    step: str | None = None,
    worktree: Path | None = None,
) -> int:
    """Prove the toolchain of a plan dir and record its lint baseline."""
    return run_steps(Run(plan, wave, stamp, "probe", dir_, None, worktree), step)


def run_tests(
    plan: Path,
    node: str,
    wave: int,
    stamp: str,
    tag: str = "",
    commit: str = "",
    step: str | None = None,
    worktree: Path | None = None,
) -> int:
    """Check that the node's tests exist, build and are selected by its test command."""
    run = Run(plan, wave, stamp, "tests", *node_dir(node), worktree, tag)
    run.test_commit = commit
    return run_steps(run, step)


def node_dir(node: str) -> tuple[str, str]:
    """The plan dir and the id of a node."""
    return (node.partition("/")[0] if "/" in node else "."), node


def reset_rounds(plan: Path, node: str) -> int:
    """Delete a node's gate and tests round history of every wave, returning how many files."""
    dir_, node_id = node_dir(node)
    suffix = "" if dir_ == "." else f"-{dir_}"
    name = re.compile(
        rf"ev[0-9]+{re.escape(suffix)}-{re.escape(node_id.rpartition('/')[2])}[.](gate|tests)-rounds"
    )
    found = [
        p
        for p in Path(f"/tmp/eagle-vision{plan}").glob("ev*-rounds")
        if name.fullmatch(p.name)
    ]
    for path in found:
        path.unlink()
    return len(found)


def run_checks(plan: Path, wave: int, stamp: str, touched: list[str], step: str) -> int:
    """Run the wave build, or the check-wave of one touched plan dir."""
    run = Run(plan, wave, stamp, "gate")
    if step == "base":
        for d in touched:
            base = run.logs / f"merge-base-{d}"
            if not base.exists():
                base.write_text(
                    run.value('git -C "$(ev_repo "$1")" rev-parse "$EV_TARGET"', d)
                    + "\n"
                )
        return 0
    log, label = run.logs / "wave-build.log", "workspace"
    if step == "wave-build":
        missing = [d for d in touched if not (run.logs / f"merge-base-{d}").exists()]
        if missing:
            print(
                f"CHECK_STATE no merge base for {','.join(missing)}: run checks base first"
            )
            return 1
        code = run.bash(
            "ev_wave_build "
            + " ".join(f'{d}="$(cat "{run.logs}/merge-base-{d}")"' for d in touched),
            log=log,
        ).returncode
    elif step.startswith("cw-"):
        label = step[3:]
        log = run.logs / f"check-wave-{label.replace('.', 'root')}.log"
        code = run.focus(
            "check-wave",
            f"{plan}/{label}",
            log=log,
            cwd=Path(run.value('ev_repo "$1"', label)),
        )
    else:
        print(f"CHECK_STATE unknown step {step}")
        return 1
    print(f"CHECK_{'FAIL' if code else 'OK'} {label} {log}")
    if code:
        for line in [
            x
            for x in log.read_text(errors="replace").splitlines()
            if EXITED_RE.search(x)
        ][:MAX_DETAILS]:
            print(f"CHECK_DETAIL {label} {line}")
    return 0


def add_parsers(add_cmd: Callable[[str, str], argparse.ArgumentParser]) -> None:
    """Add the gate, tests, probe, checks, lint and reset commands to focus.py."""
    add_cmd(
        "reset", "Forget a node's failed gate and tests rounds, once its cause is fixed"
    ).add_argument("node")
    outside = add_cmd(
        "outside", "Print the files outside a node's scope, exit 1 if any"
    )
    outside.add_argument("id")
    outside.add_argument("files", nargs="*")
    for name, help_text, arg in (
        ("gate", "Gate a node: sync, install, build, lint, check, commit", "node"),
        ("tests", "Check a node's tests exist, build and are selected", "node"),
        ("probe", "Prove a plan dir's toolchain and record its lint baseline", "sub"),
        ("checks", "Run the wave build, or one plan dir's check-wave", "step"),
        ("lint", "Lint a node against the lint baseline, keeping its stage", "node"),
    ):
        parser = add_cmd(name, help_text)
        if arg == "sub":
            parser.add_argument(arg, nargs="?", default=".")
        else:
            parser.add_argument(arg)
        parser.add_argument("--wave", type=int, default=0)
        parser.add_argument("--stamp", default="run")
        if name == "lint":
            continue
        if name == "checks":
            parser.add_argument("--touched", default="")
            continue
        parser.add_argument("--step", default=None)
        parser.add_argument("--worktree", type=Path, default=None)
        if name != "probe":
            parser.add_argument("--attempt", default="")
        if name == "tests":
            parser.add_argument("--commit", default="")
    prs.add_parsers(add_cmd)
    land_wave.add_parsers(add_cmd)
    land_merge.add_parsers(add_cmd)
    briefs.add_parsers(add_cmd)
    triage.add_parsers(add_cmd)


COMMANDS: dict[str, Callable[[argparse.Namespace], None]] = {
    **prs.COMMANDS,
    **briefs.COMMANDS,
    **triage.COMMANDS,
    "reset": lambda a: print(
        f"reset {a.node}: {reset_rounds(a.dir.absolute(), a.node)} round files"
    ),
    "lint": lambda a: sys.exit(run_lint(a.dir.absolute(), a.node, a.wave, a.stamp)),
    "gate": lambda a: sys.exit(
        run_gate(
            a.dir.absolute(), a.node, a.wave, a.stamp, a.attempt, a.step, a.worktree
        )
    ),
    "tests": lambda a: sys.exit(
        run_tests(
            a.dir.absolute(),
            a.node,
            a.wave,
            a.stamp,
            a.attempt,
            a.commit,
            a.step,
            a.worktree,
        )
    ),
    "probe": lambda a: sys.exit(
        run_probe(a.dir.absolute(), a.sub, a.wave, a.stamp, a.step, a.worktree)
    ),
    "checks": lambda a: sys.exit(
        run_checks(
            a.dir.absolute(),
            a.wave,
            a.stamp,
            [d for d in a.touched.split(",") if d],
            a.step,
        )
    ),
    **land_wave.COMMANDS,
    **land_merge.COMMANDS,
}
