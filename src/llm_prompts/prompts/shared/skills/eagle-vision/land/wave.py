"""The scout, setup, resume, scripts and lead commands of focus.py: a wave's start."""

from __future__ import annotations

from contextlib import chdir
import os
from pathlib import Path
import re
import sys
from typing import TYPE_CHECKING, Any

from ev_run import SKILL_DIR, Run, plan_dir, run_logged

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable, Mapping

WAVE_RE = re.compile(r"### Wave (\d+)")
NODE_RE = re.compile(r"- \[.\] (\S+)")
_SHARED = "// focus.py scripts puts flows/shared.js here\n"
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
    import focus

    for node_wave, node_id in ids:
        slug = node_id.rpartition("/")[2]
        dir_ = plan_dir(node_id)
        done = (run.plan / dir_ / "nodes" / "done" / f"{slug}.md").is_file()
        text = focus.find_node_path(run.plan / dir_, slug).read_text()
        lead = " lead" if focus.front_value(text, "lead") is not None else ""
        if node_wave < run.wave and done and not lead:
            emit(run, PRE_CHECK, dir_, node_id)
        elif node_wave == run.wave:
            ready = run.focus("ready", str(run.plan), node_id, cwd=run.plan) == 0
            state = "done" if done else "todo"
            print(f"NODE {node_id} {'ready' if ready else 'notready'} {state}{lead}")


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
    """Write the build-plan child scripts, with flows/shared.js spliced in, flat into <plan>/.ev and print that dir."""
    out = plan / ".ev"
    out.mkdir(exist_ok=True)
    shared = (SKILL_DIR / "flows" / "shared.js").read_text(encoding="utf-8")
    for name in ("build-wave.js", "flows/land-wave.js"):
        text = (SKILL_DIR / name).read_text(encoding="utf-8")
        if text.count(_SHARED) != 1:
            raise SystemExit(f"{name} must hold the line {_SHARED.strip()!r} once")
        (out / Path(name).name).write_text(
            text.replace(_SHARED, shared), encoding="utf-8"
        )
    (out / ".gitignore").write_text("*\n")
    print(out)
    return 0


def lead(run: Run, *, run_steps: bool) -> int:
    """Run a lead node's steps with --run, then its check, printing the outcome."""
    import focus

    base = run.plan / run.dir
    slug = run.slug
    node_id = str(run.node_id)
    focus.require_known_node(base, slug)
    text = focus.find_node_path(base, slug).read_text()
    if focus.front_value(text, "lead") is None:
        raise SystemExit(f"'{node_id}' is not a lead node")
    if run_steps:
        done = run.bash('ev_lead "$@"', node_id, run.dir)
        sys.stderr.write(done.stdout + done.stderr)
        if done.returncode:
            print(f"LEAD_FAIL {node_id} {done.returncode}")
            return 0
    if focus.require_known_node(base, slug)[slug]["stage"] != "done":
        repo = run.value('ev_repo "$@"', run.dir)
        if not repo:
            raise SystemExit(f"no repo for {run.dir}")
        try:
            with chdir(repo):
                focus.cmd_built(base, slug)
                focus.cmd_check(base, slug)
        except SystemExit:
            print(f"LEAD_DUE {node_id} {run.dir}")
            return 0
    print(f"LEAD_DONE {node_id}")
    return 0


def earliest_waves(
    nodes: Mapping[str, Mapping[str, Any]], all_nodes: Mapping[str, Mapping[str, Any]]
) -> dict[str, int]:
    """Each node's earliest wave, by longest dependency path."""
    earliest: dict[str, int] = {}

    def earliest_wave(node_id: str) -> int:
        if node_id not in earliest:
            earliest[node_id] = (
                0
                if all_nodes[node_id]["contract"]
                else 1
                + max(
                    (
                        earliest_wave(dep)
                        for dep in all_nodes[node_id]["depends"]
                        if dep in all_nodes
                    ),
                    default=0,
                )
            )
        return earliest[node_id]

    for node_id in nodes:
        earliest_wave(node_id)
    return earliest


def is_contract(links: Mapping[str, list[str]], test: str | None) -> bool:
    """Whether a node has outputs but no scope, no depends and no test command."""
    return (
        bool(links.get("outputs"))
        and not links.get("scope")
        and not links.get("depends")
        and test is None
    )


def add_parsers(add_cmd: Callable[[str, str], argparse.ArgumentParser]) -> None:
    """Add the scout, setup, resume and scripts commands to focus.py."""
    add_cmd(
        "scripts",
        "Write the build-plan child scripts, with flows/shared.js spliced in, flat into <plan>/.ev and print that dir.",
    )
    for name, help_text in (
        ("scout", "List a wave's nodes and check the earlier waves"),
        ("setup", "Create the worktree of a node"),
        ("resume", "Prepare the existing worktree of a node"),
        ("lead", "Run a lead node's steps and check it"),
    ):
        parser = add_cmd(name, help_text)
        if name != "scout":
            parser.add_argument("node")
        parser.add_argument("--wave", type=int, default=0)
        parser.add_argument("--stamp", required=True)
        if name == "lead":
            parser.add_argument("--run", action="store_true")
        if name == "resume":
            parser.add_argument("--done", action="store_true")
            parser.add_argument("--rebuild", action="store_true")


COMMANDS: dict[str, Callable[[argparse.Namespace], None]] = {
    "scout": lambda a: sys.exit(scout(a.dir.absolute(), a.wave, a.stamp)),
    "setup": lambda a: sys.exit(setup(node_run(a))),
    "resume": lambda a: sys.exit(resume(node_run(a), done=a.done, rebuild=a.rebuild)),
    "scripts": lambda a: sys.exit(scripts(a.dir.absolute())),
    "lead": lambda a: sys.exit(lead(node_run(a), run_steps=a.run)),
}
