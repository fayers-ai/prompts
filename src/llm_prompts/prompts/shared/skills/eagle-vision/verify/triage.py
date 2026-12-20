"""The triage command of focus.py: classify the failing tests of a wave's check logs."""

from __future__ import annotations

from pathlib import Path
import re
import sys
from typing import TYPE_CHECKING

from ev_gate import EXITED_RE

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable

FAIL_RE = re.compile(r"^(?:FAILED|FAIL|ERROR)[ :]+(\S+)")
TOOL_ERROR_RE = re.compile(r"^(\S+?)(?:\(\d+,\d+\)|:\d+(?::\d+)?)(?::| -) error\b")
ROOT = "."


def log_labels(logs: Path) -> list[tuple[str, Path]]:
    """The label and path of each check log of a wave."""
    found = [("workspace", logs / "wave-build.log")]
    for path in sorted(logs.glob("check-wave-*.log")):
        label = path.stem.removeprefix("check-wave-")
        found.append((ROOT if label == "root" else label, path))
    return [(label, path) for label, path in found if path.is_file()]


def failing_tests(text: str) -> list[str]:
    """The distinct failing test names and error paths of a log, in order."""
    lines = text.splitlines()
    names = (FAIL_RE.match(x) or TOOL_ERROR_RE.match(x) for x in lines)
    return list(dict.fromkeys(m.group(1) for m in names if m))


def is_red(text: str) -> bool:
    """Whether a log holds a failed command or an error line."""
    return any(EXITED_RE.search(line) for line in text.splitlines())


def log_failures(log: Path) -> list[str]:
    """The failures of a log: each failing name, else the log name if it is red."""
    text = log.read_text(encoding="utf-8", errors="replace")
    return failing_tests(text) or [log.name] * is_red(text)


def plan_nodes(plan: Path) -> dict[str, dict[str, object]]:
    """Every node of a plan by id, with its plan dir, scope and test command."""
    import focus

    plans = focus.child_plans(plan)
    nodes: dict[str, dict[str, object]] = {}
    for base in plans or [plan]:
        label = base.name if plans else ROOT
        for node_id, node in focus.load_nodes(base).items():
            text = focus.find_node_path(base, node_id).read_text()
            nodes[f"{label}/{node_id}" if plans else node_id] = {
                "dir": label,
                "stage": node["stage"],
                "scope": node["scope"],
                "test": focus.node_test_command(text) or "",
            }
    return nodes


def owners(nodes: dict[str, dict[str, object]], dir_: str, test: str) -> list[str]:
    """The nodes whose scope holds the test file, else whose test names it."""
    import focus

    path = test.partition("::")[0]
    pool = [i for i, n in nodes.items() if dir_ in {"workspace", n["dir"]}]
    by_scope = [
        i
        for i in pool
        if any(focus.scope_overlaps(path, e) for e in nodes[i]["scope"])  # type: ignore[attr-defined]
    ]
    return by_scope or [i for i in pool if path in str(nodes[i]["test"])]


def classify(
    nodes: dict[str, dict[str, object]],
    dir_: str,
    test: str,
    merged: set[str],
    unmerged: set[str],
) -> str:
    """The triage line of one failing test."""
    found = owners(nodes, dir_, test)
    if not found:
        return f"TRIAGE_UNMAPPED {dir_} {test}"

    def done(node_id: str) -> bool:
        return node_id in merged or (
            node_id not in unmerged and nodes[node_id]["stage"] == "done"
        )

    node = next((i for i in found if not done(i)), found[0])
    if done(node):
        kind = "regression"
    else:
        kind = "unbuilt" if node in unmerged else "plan-defect"
    return f"TRIAGE {kind} {dir_} {test} {node}"


def run_triage(plan: Path, wave: int, stamp: str, merged: str, unmerged: str) -> int:
    """Print a line per failing test of the wave's check logs, 1 on an error."""
    root = Path(f"/tmp/eagle-vision{plan}")  # ruff: ignore[hardcoded-temp-file]
    logs = root / f"wave-{wave}" / stamp
    nodes = plan_nodes(plan)
    if not nodes or not logs.is_dir():
        print(f"TRIAGE_STATE no nodes or no check logs in {logs}")
        return 1
    lines = [
        classify(
            nodes,
            label,
            test,
            {i for i in merged.split(",") if i},
            {i for i in unmerged.split(",") if i},
        )
        for label, log in log_labels(logs)
        for test in log_failures(log)
    ]
    print("\n".join(lines))
    return 0


def add_parsers(add_cmd: Callable[[str, str], argparse.ArgumentParser]) -> None:
    """Add the triage command to focus.py."""
    parser = add_cmd(
        "triage",
        "Classify a wave's failing tests: unbuilt, regression, plan-defect, unmapped",
    )
    parser.add_argument("--wave", type=int, default=0)
    parser.add_argument("--stamp", required=True)
    parser.add_argument("--merged", default="")
    parser.add_argument("--unmerged", default="")


COMMANDS: dict[str, Callable[[argparse.Namespace], None]] = {
    "triage": lambda a: sys.exit(
        run_triage(a.dir.absolute(), a.wave, a.stamp, a.merged, a.unmerged)
    ),
}
