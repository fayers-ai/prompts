"""The merge and cleanup commands of focus.py: the end of a build wave."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import TYPE_CHECKING

from ev_run import SKILL_DIR, HaltError, Run, plan_dir, run_logged

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable


def state(message: str) -> HaltError:
    """Print an error that is no result of a node."""
    print(f"MERGE_STATE {message}")
    return HaltError()


def git(cwd: Path, *args: str, log: Path | None = None) -> tuple[int, str]:
    """Run git in a folder, returning its exit code and stripped output."""
    done = run_logged(["git", *args], log, cwd=cwd)
    return done.returncode, (done.stdout or "").strip()


def join(run: Run) -> int:
    """Run focus.py join once per wave, which must find nothing to join."""
    out = run.logs / "join.txt"
    if not out.exists():
        done = run_logged(
            [sys.executable, str(SKILL_DIR / "focus.py"), "join", str(run.plan)],
            cwd=run.plan,
        )
        tmp, err = Path(f"{out}.tmp"), Path(f"{out}.err")
        tmp.write_text(done.stdout)
        err.write_text(done.stderr)
        if done.returncode:
            raise state(f"focus.py join failed {err}")
        tmp.replace(out)
    text = out.read_text().rstrip("\n")
    for line in [] if text == "nothing to join" else text.splitlines():
        print(f"MERGE_JOIN {line}")
    return int(text != "nothing to join")


def record_commit(node: Run, sha: str) -> None:
    """Write the sha a node landed as into the front matter of its done file."""
    import focus

    path = node.node_file("done")
    if not path.is_file():
        raise state(f"{node.node_id} has no done file {path}")
    focus.write_atomic(
        path,
        focus.replace_front_lines(path.read_text(), {"commit"}, [f"commit: {sha}"]),
    )


def rebase_blocker(node: Run, branch: str) -> str:
    """Why a node's worktree cannot be rebased, or an empty string."""
    pkg = node.pkg
    if not pkg.is_dir():
        return f"nocd {pkg}"
    if git(pkg, "branch", "--show-current")[1] != branch:
        return f"{node.node_id} worktree not on {branch}"
    for name in ("rebase-merge", "rebase-apply"):
        if (pkg / git(pkg, "rev-parse", "--git-path", name)[1]).exists():
            return f"{node.node_id} rebase already in progress in {pkg}"
    code, dirty = git(pkg, "status", "--porcelain")
    if code:
        return f"{node.node_id} git status failed"
    return f"{node.node_id} worktree not clean" if dirty else ""


def merge_node(node: Run, repo: Path, target: str, branch: str, log: str) -> None:
    """Fast-forward the target to a node's branch, rebasing it first."""
    if git(repo, "merge-base", "--is-ancestor", branch, target)[0] == 0:
        sha = git(repo, "rev-parse", branch)[1]
    else:
        if blocker := rebase_blocker(node, branch):
            raise state(blocker)
        pkg = node.pkg
        if git(pkg, "rebase", target, log=Path(f"{log}-rebase.log"))[0]:
            files = " ".join(
                git(pkg, "diff", "--name-only", "--diff-filter=U")[1].split()
            )
            if git(pkg, "rebase", "--abort")[0]:
                raise state(f"{node.node_id} rebase --abort failed in {pkg}")
            if not files:
                raise state(
                    f"{node.node_id} rebase failed without conflicts {log}-rebase.log"
                )
            print(f"MERGE_CONFLICT {node.node_id} {files}")
            return
        if git(repo, "merge", "--ff-only", branch, log=Path(f"{log}-ff.log"))[0]:
            raise state(f"{node.node_id} fast-forward failed {log}-ff.log")
        sha = git(repo, "rev-parse", "HEAD")[1]
    record_commit(node, sha)
    print(f"MERGED {node.node_id} {sha}")


def merge_dir(run: Run, stamp: str, dir_: str, tag: str, nodes: dict[str, str]) -> None:
    """Merge the passed nodes of one plan dir onto the target branch of its repo."""
    done = run.bash('ev_repo "$@"', dir_)
    if done.returncode:
        raise state(f"no repo for {dir_}")
    repo = Path(done.stdout.strip())
    if not repo.is_dir():
        raise state(f"nocd {repo}")
    target = run.target
    print(f"MERGE_TARGET {target}")
    if git(repo, "branch", "--show-current")[1] != target:
        raise state(f"{dir_} repo not on {target}")
    code, dirty = git(repo, "status", "--porcelain")
    if code:
        raise state(f"{dir_} git status failed")
    if dirty:
        raise state(f"{dir_} repo not clean")
    base = run.logs / f"merge-base-{dir_}"
    if not base.is_file():
        code, tip = git(repo, "rev-parse", target)
        if code:
            raise state(f"{dir_} base not recorded")
        base.write_text(f"{tip}\n")
    for node_id, branch in nodes.items():
        node = Run(run.plan, run.wave, stamp, "gate", dir_, node_id)
        merge_node(node, repo, target, branch, f"{run.logs}/merge-{tag}-{node.name}")


def run_step(run: Run, stamp: str, step: str, args: argparse.Namespace) -> int:
    """Run the join, or the merge of one touched plan dir."""
    if step == "join":
        return join(run)
    dir_ = step.removeprefix("pkg-")
    nodes = dict(n.partition("=")[::2] for n in args.nodes)
    merge_dir(
        run,
        stamp,
        dir_,
        args.tag,
        {i: b for i, b in nodes.items() if plan_dir(i) == dir_},
    )
    return 0


def merge(
    plan: Path, wave: int, stamp: str, step: str, args: argparse.Namespace
) -> int:
    """Run one step of a wave's merge: the join, then each touched plan dir."""
    run = Run(plan, wave, stamp, "gate")
    steps = ["join", *(f"pkg-{d}" for d in args.touched.split(",") if d)]
    if step not in steps:
        print(f"MERGE_STATE unknown step {step}")
        return 1
    finished = run.logs / f"merge-{args.tag}.state"
    index = steps.index(step)
    before = finished.read_text().split() if finished.exists() else []
    if index and steps[index - 1] not in before:
        print(f"MERGE_STATE step {steps[index - 1]} did not finish")
        return 1
    finished.write_text("\n".join(before if index else []))
    try:
        if run_step(run, stamp, step, args):
            return 1
    except HaltError:
        return 1
    with finished.open("a") as out:
        out.write(f"\n{step}\n")
    print(f"MERGE_STEP {step}")
    return 0


def replay_prep(run: Run, branch: str, patch: Path) -> int:
    """Save a node's change as a patch, reset its branch to the target and reopen it."""
    pkg, target = run.pkg, run.target
    if blocker := rebase_blocker(run, branch):
        print(f"REPLAY_FAIL {blocker}")
        return 1
    saved = git(pkg, "diff", "--binary", f"--output={patch}", f"{target}...HEAD")
    if saved[0] or git(pkg, "reset", "-q", "--hard", target)[0]:
        print("REPLAY_FAIL saving the change or resetting the branch failed")
        return 1
    if run.focus("reopen", str(run.plan), str(run.node_id), cwd=run.plan) or run.focus(
        "start", str(run.plan), str(run.node_id), cwd=run.plan
    ):
        print(f"REPLAY_FAIL reopen or start of {run.node_id} failed")
        return 1
    print(f"REPLAY_READY {patch}")
    return 0


def cleanup(run: Run, *, probes: bool) -> int:
    """Remove the worktree of a node or probe where it holds nothing unmerged."""
    keep = run.value('ev_keep "$@"', run.name, run.dir)
    if keep:
        print(f"KEEP {run.name} {keep}")
    else:
        print(f"REMOVE {run.name}")
        log = run.logs / f"remove-{run.name}.log"
        script = 'ev_worktree_remove "$@"'
        if probes:
            script = f'ev_teardown "$@" && {script}'
        if run.bash(script, run.name, run.dir, log=log).returncode:
            print(f"REMOVE_FAIL {run.name} {log}")
    print(f"CLEANUP_STEP {run.name}")
    return 0


def cleanup_run(args: argparse.Namespace) -> Run:
    """The run of the probe of a plan dir, or of a node."""
    plan = args.dir.absolute()
    if args.probes:
        return Run(plan, args.wave, args.stamp, "probe", args.target)
    return Run(plan, args.wave, args.stamp, "gate", plan_dir(args.target), args.target)


def replay_run(args: argparse.Namespace) -> Run:
    """The run of the node a replay prepares."""
    plan = args.dir.absolute()
    return Run(plan, args.wave, args.stamp, "gate", plan_dir(args.node), args.node)


def add_parsers(add_cmd: Callable[[str, str], argparse.ArgumentParser]) -> None:
    """Add the merge and cleanup commands to focus.py."""
    merge_parser = add_cmd("merge", "Run one step of a wave's merge")
    merge_parser.add_argument("step")
    merge_parser.add_argument("--tag", default="1")
    merge_parser.add_argument("--touched", default="")
    merge_parser.add_argument("--nodes", nargs="*", default=[], metavar="ID=BRANCH")
    cleanup_parser = add_cmd(
        "cleanup", "Remove a node's worktree, or a plan dir's probe"
    )
    cleanup_parser.add_argument("target")
    cleanup_parser.add_argument("--probes", action="store_true")
    replay_parser = add_cmd(
        "replay-prep", "Save a node's change and reset its branch for a replay"
    )
    replay_parser.add_argument("node")
    replay_parser.add_argument("--branch", required=True)
    replay_parser.add_argument("--patch", type=Path, required=True)
    for parser in (merge_parser, cleanup_parser, replay_parser):
        parser.add_argument("--wave", type=int, default=0)
        parser.add_argument("--stamp", required=True)


COMMANDS: dict[str, Callable[[argparse.Namespace], None]] = {
    "merge": lambda a: sys.exit(merge(a.dir.absolute(), a.wave, a.stamp, a.step, a)),
    "cleanup": lambda a: sys.exit(cleanup(cleanup_run(a), probes=a.probes)),
    "replay-prep": lambda a: sys.exit(
        replay_prep(replay_run(a), a.branch, a.patch.absolute())
    ),
}
