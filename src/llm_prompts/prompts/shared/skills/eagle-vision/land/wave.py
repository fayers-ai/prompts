"""The scout, setup, resume and scripts commands of focus.py: a wave's start."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import sys
from typing import TYPE_CHECKING

from ev_run import SKILL_DIR, Run, plan_dir, run_logged

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable

WAVE_RE = re.compile(r"### Wave (\d+)")
NODE_RE = re.compile(r"- \[.\] (\S+)")
PRE_CHECK = (
    'repo=$(ev_repo "$1") || { echo "PRE_MISSING $2 nocd"; exit 0; }; '
    'subject=$(ev_node_subject "$2"); '
    'if (cd "$repo" && git log --format=%s "$EV_TARGET" < /dev/null '
    '| grep -Fxq -- "$subject"); then echo "PRE_OK $2"; '
    'else echo "PRE_MISSING $2"; fi'
)


def node_run(args: argparse.Namespace) -> Run:
    """The run of the node named on the command line."""
    dir_ = args.node.partition("/")[0] if "/" in args.node else "."
    return Run(args.dir.absolute(), args.wave, args.stamp, "gate", dir_, args.node)


def emit(run: Run, script: str, *args: str) -> None:
    """Run a hook script, printing what it prints."""
    done = run.bash(script, *args)
    sys.stdout.write(done.stdout)
    sys.stderr.write(done.stderr)


def wave_ids(text: str) -> list[tuple[int, str]]:
    """The wave and id of each node listed by focus.py waves."""
    ids: list[tuple[int, str]] = []
    current = 0
    for line in text.splitlines():
        if heading := WAVE_RE.match(line):
            current = int(heading[1])
        elif found := NODE_RE.match(line):
            ids.append((current, found[1]))
    return ids


def scout_nodes(run: Run, ids: list[tuple[int, str]]) -> None:
    """Print the preflight of earlier nodes and the readiness of the wave's nodes."""
    for node_wave, node_id in ids:
        slug = node_id.rpartition("/")[2]
        dir_ = plan_dir(node_id)
        done = (run.plan / dir_ / "nodes" / "done" / f"{slug}.md").is_file()
        if node_wave < run.wave and done:
            emit(run, PRE_CHECK, dir_, node_id)
        elif node_wave == run.wave:
            ready = run.focus("ready", str(run.plan), node_id, cwd=run.plan) == 0
            state = "done" if done else "todo"
            print(f"NODE {node_id} {'ready' if ready else 'notready'} {state}")


def scout(plan: Path, wave: int, stamp: str) -> int:
    """List the nodes of a wave, after syncing each repo and the earlier waves."""
    run = Run(plan, wave, stamp, "gate")
    waves = run.logs / "waves.txt"
    if not plan.is_dir():
        print("SCOUT_FAIL nocd")
        return 1
    focus = [sys.executable, str(SKILL_DIR / "focus.py")]
    if run_logged([*focus, "waves", str(plan)], waves, cwd=plan).returncode:
        print(f"SCOUT_FAIL waves {waves}")
        return 1
    ids = wave_ids(waves.read_text())
    dirs = sorted({plan_dir(i) for _, i in ids})
    for dir_ in dirs:
        log = run.logs / f"upstream-{dir_.replace('.', 'root')}.log"
        if run.bash('ev_upstream_sync "$@"', dir_, log=log).returncode:
            print(f"PRE_FAIL {dir_} {log}")
    scout_nodes(run, ids)
    print(f"SCOUT_CPUS {os.cpu_count()}")
    print(f"SCOUT_DIRS {' '.join(dirs)}")
    if max((w for w, _ in ids), default=0) <= wave:
        print("SCOUT_LAST")
    print("SCOUT_END")
    return 0


def setup(run: Run) -> int:
    """Create the worktree of a node and start it."""
    emit(
        run,
        'ev_worktree_add "$@" < /dev/null || echo "SETUP_FAIL $1 add"; ev_sync "$@"',
        run.name,
        run.dir,
    )
    started = run.focus("start", str(run.plan), str(run.node_id), cwd=run.plan)
    if run.node_file().is_file() and started:
        print(f"SETUP_FAIL {run.name} start")
    emit(run, 'ev_rows "$@"', run.name, run.dir)
    return 0


def resume(run: Run, *, done: bool, rebuild: bool) -> int:
    """Prepare the existing worktree of a node for a resumed build."""
    pkg = run.pkg
    if not pkg.is_dir():
        print(f"NO_WORKTREE {run.name}")
        return 0
    emit(run, 'ev_sync "$@"', run.name, run.dir)
    if done:
        if run.git("status", "--porcelain"):
            subject = run.value('ev_node_subject "$@"', str(run.node_id))
            if any(
                run_logged(["git", *step], cwd=pkg).returncode
                for step in (["add", "-A"], ["commit", "-q", "-m", subject])
            ):
                print(f"SETUP_FAIL {run.name} commit")
    elif (
        not rebuild
        and (run.node_file().is_file() or run.node_file("building").is_file())
        and run.focus("built", str(run.plan), str(run.node_id), cwd=pkg)
    ):
        print(f"SETUP_FAIL {run.name} built")
    emit(run, 'ev_rows "$@"', run.name, run.dir)
    return 0


def scripts(plan: Path) -> int:
    """Copy the build-plan child scripts flat into <plan>/.ev and print that dir."""
    out = plan / ".ev"
    out.mkdir(exist_ok=True)
    for name in ("build-wave.js", "flows/land-wave.js"):
        shutil.copyfile(SKILL_DIR / name, out / Path(name).name)
    (out / ".gitignore").write_text("*\n")
    print(out)
    return 0


def add_parsers(add_cmd: Callable[[str, str], argparse.ArgumentParser]) -> None:
    """Add the scout, setup, resume and scripts commands to focus.py."""
    add_cmd("scripts", "Copy the build-plan child scripts into the plan's .ev dir")
    for name, help_text in (
        ("scout", "List a wave's nodes and check the earlier waves"),
        ("setup", "Create the worktree of a node"),
        ("resume", "Prepare the existing worktree of a node"),
    ):
        parser = add_cmd(name, help_text)
        if name != "scout":
            parser.add_argument("node")
        parser.add_argument("--wave", type=int, default=0)
        parser.add_argument("--stamp", default="pi")
        if name == "resume":
            parser.add_argument("--done", action="store_true")
            parser.add_argument("--rebuild", action="store_true")


COMMANDS: dict[str, Callable[[argparse.Namespace], None]] = {
    "scout": lambda a: sys.exit(scout(a.dir.absolute(), a.wave, a.stamp)),
    "setup": lambda a: sys.exit(setup(node_run(a))),
    "resume": lambda a: sys.exit(resume(node_run(a), done=a.done, rebuild=a.rebuild)),
    "scripts": lambda a: sys.exit(scripts(a.dir.absolute())),
}
