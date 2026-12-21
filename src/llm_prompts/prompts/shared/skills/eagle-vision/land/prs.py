"""The prs command of focus.py: group a plan's nodes into pull requests."""

from __future__ import annotations

from contextlib import redirect_stdout
import io
import re
import sys
from typing import TYPE_CHECKING, Any, NamedTuple

from land.wave import earliest_waves

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable, Mapping
    from pathlib import Path
    from types import ModuleType

LEADS = ("release", "step")
MARKS = ("open", "merged")
MERGED_LEVEL = len(MARKS)
SUBJECT_RE = re.compile(r"(\w+)(?:\([^)]*\))?(!)?:")
TEST_DIRS = ("tests", "test", "__tests__")
TEST_FILE_RE = re.compile(r"test_.*|.*_test\..*|.*\.test\..*|.*\.spec\..*")
DOCS_DIRS = ("docs", "doc")


class Pr(NamedTuple):
    """A pull request: its key, plan dir and node ids in wave then id order."""

    key: str
    dir: str
    nodes: tuple[str, ...]


def is_test_path(path: str) -> bool:
    """Whether a scope path is a test directory or file."""
    return any(s in TEST_DIRS or TEST_FILE_RE.fullmatch(s) for s in path.split("/"))


def is_docs_path(path: str) -> bool:
    """Whether a scope path is in a docs directory or is a README."""
    return any(
        s in DOCS_DIRS or s.split(".")[0].upper() == "README" for s in path.split("/")
    )


def subject_type(node: Mapping[str, Any]) -> str | None:
    """A node's commit type from its links: test, docs or refactor, else None."""
    scope = node["scope"]
    if scope and all(is_test_path(path) for path in scope):
        return "test"
    if scope and all(is_docs_path(path) for path in scope):
        return "docs"
    return "refactor" if node["deletes"] and not node["outputs"] else None


def full_id(node_id: str, own: str) -> str:
    """A node id as '<dir>/<node>', a bare id being a node of the plan dir own."""
    return node_id if "/" in node_id else f"{own}/{node_id}"


class Plan:
    """The nodes of a plan dir and its siblings, grouped into pull requests."""

    def __init__(self, host: ModuleType, base: Path) -> None:
        """Load the nodes, read their front matter and group them."""
        self.host = host
        plans = host.child_plans(base)
        self.parent = bool(plans)
        if plans:
            raw = host.load_children(plans)
            self.root, self.shown = base, [p.name for p in plans]
        else:
            raw = host.with_siblings(base, host.load_nodes(base))
            self.root, self.shown = base.resolve().parent, [base.resolve().name]
        own = self.shown[0]
        self.nodes = {
            full_id(key, own): {
                **node,
                "depends": [full_id(dep, own) for dep in node["depends"]],
            }
            for key, node in raw.items()
        }
        self.meta = {key: self.read(key) for key in self.nodes}
        self.waves = host.compute_waves(self.nodes, self.nodes)
        self.anc = {key: host.ancestors(self.nodes, key) for key in self.nodes}
        self.prs = self.group()
        self.pr_of = {node: pr for pr in self.prs for node in pr.nodes}

    def read(self, key: str) -> dict[str, str | None]:
        """A node's lead, subject, commit and pr front-matter values."""
        dir_, _, name = key.partition("/")
        text = self.host.find_node_path(self.root / dir_, name).read_text()
        lead = self.host.front_value(text, "lead")
        if lead is not None and lead not in LEADS:
            raise SystemExit(f"{key}: unknown lead '{lead}', want release or step")
        return {
            name: self.host.front_value(text, name)
            for name in ("lead", "subject", "commit", "pr")
        }

    def group(self) -> list[Pr]:
        """Group each dir's non-lead, non-contract nodes into the PR of the next release node."""
        prs: list[Pr] = []
        for dir_ in sorted({key.partition("/")[0] for key in self.nodes}):
            members = sorted(
                (key for key in self.nodes if key.partition("/")[0] == dir_),
                key=lambda key: (self.waves[key], key),
            )
            left = [
                key
                for key in members
                if not self.meta[key]["lead"] and not self.nodes[key]["contract"]
            ]
            for release in [k for k in members if self.meta[k]["lead"] == "release"]:
                taken = tuple(node for node in left if node in self.anc[release])
                left = [node for node in left if node not in taken]
                if taken:
                    prs.append(Pr(release, dir_, taken))
            if left:
                prs.append(Pr(f"{dir_}:tail", dir_, tuple(left)))
        return prs

    def show(self, key: str) -> str:
        """A node or PR key as focus.py prints it."""
        return key if self.parent else key.removeprefix(f"{self.shown[0]}/")

    def visible(self) -> list[Pr]:
        """The PRs of the plan dirs the command was given."""
        return [pr for pr in self.prs if pr.dir in self.shown]

    def find(self, key: str) -> Pr:
        """The visible PR with a key."""
        for pr in self.visible():
            if self.show(pr.key) == key:
                return pr
        known = ", ".join(self.show(pr.key) for pr in self.visible())
        raise SystemExit(f"unknown PR '{key}', known: {known}")

    def level(self, pr: Pr) -> int:
        """The lowest recorded pr value of a PR's nodes: 0 unset, 1 open, 2 merged."""
        return min(
            MARKS.index(mark) + 1 if (mark := self.meta[n]["pr"]) in MARKS else 0
            for n in pr.nodes
        )

    def state(self, pr: Pr) -> str:
        """A PR's state: building, waiting, due, open or merged."""
        if level := self.level(pr):
            return MARKS[level - 1]
        if any(self.nodes[n]["stage"] != "done" for n in pr.nodes):
            return "building"
        held = {
            self.pr_of[a].key
            for n in pr.nodes
            for a in self.anc[n]
            if a in self.pr_of and self.pr_of[a] != pr
        }
        merged = all(self.level(p) == MERGED_LEVEL for p in self.prs if p.key in held)
        return "due" if merged else "waiting"

    def mergeable(self, pr: Pr) -> bool:
        """Whether a PR may merge: a tail after the other PRs of its dir, else after its lead ancestors ran."""
        if pr.key == f"{pr.dir}:tail":
            return all(
                self.level(p) == MERGED_LEVEL
                for p in self.prs
                if p.dir == pr.dir and p != pr
            )
        return all(
            self.nodes[a]["stage"] == "done"
            for a in self.anc[pr.key]
            if self.meta[a]["lead"]
        )

    def subject(self, node: str) -> str | None:
        """A node's stored subject, else its type from scope followed by a colon."""
        if stored := self.meta[node]["subject"]:
            return stored
        kind = subject_type(self.nodes[node])
        return f"{kind}: {node}" if kind else None

    def kind(self, pr: Pr) -> str:
        """A PR's title type: feat if any node is feat, else fix, else the first node's."""
        found = [
            m
            for n in pr.nodes
            if (subject := self.subject(n)) and (m := SUBJECT_RE.match(subject))
        ]
        kinds = [m[1] for m in found]
        if not kinds:
            return "-"
        kind = "feat" if "feat" in kinds else "fix" if "fix" in kinds else kinds[0]
        return kind + ("!" if any(m[2] for m in found) else "")

    def mark(self, pr: Pr, value: str) -> None:
        """Record a pr value on every node of a PR."""
        for node in pr.nodes:
            dir_, _, name = node.partition("/")
            with redirect_stdout(io.StringIO()):
                self.host.set_front_line(self.root / dir_, name, "pr", value, "pr")


def list_prs(plan: Plan) -> None:
    """Print each PR and its nodes with their commits."""
    for pr in plan.visible():
        key = plan.show(pr.key)
        print(f"PR {key} {plan.state(pr)} {plan.kind(pr)} {pr.dir}")
        for node in pr.nodes:
            print(f"PR_NODE {key} {plan.show(node)} {plan.meta[node]['commit'] or '-'}")


def print_due(plan: Plan) -> None:
    """Print the PRs to open and to merge now."""
    for pr in plan.visible():
        key, state = plan.show(pr.key), plan.state(pr)
        if state == "due":
            print(f"PR_OPEN {key} {plan.kind(pr)}")
        elif state == "open" and plan.mergeable(pr):
            print(f"PR_MERGE {key}")


def check_title(plan: Plan, key: str, title: str) -> None:
    """Print whether a title carries the PR's type, exiting 1 if not."""
    want = plan.kind(plan.find(key))
    found = SUBJECT_RE.match(title)
    if found and found[1] + ("!" if found[2] else "") == want:
        print(f"TITLE_OK {key}")
        return
    print(f"TITLE_FAIL {key} want {want}")
    sys.exit(1)


def run(args: argparse.Namespace) -> None:
    """Run the prs command."""
    import focus

    plan = Plan(focus, args.dir)
    if args.mark:
        key, value = args.mark
        if value not in MARKS:
            raise SystemExit(f"unknown PR state '{value}', want open or merged")
        plan.mark(plan.find(key), value)
        print(f"PR_MARK {key} {value}")
    elif args.check_title:
        check_title(plan, *args.check_title)
    elif args.due:
        print_due(plan)
    else:
        list_prs(plan)


def join_warnings(base: Path, prefix: str) -> list[str]:
    """Warn of tail nodes that no lead: release node depends on, for join."""
    import focus

    plan = Plan(focus, base)
    own = plan.shown[0]
    releases = [
        plan.waves[key]
        for key in plan.nodes
        if key.startswith(f"{own}/") and plan.meta[key]["lead"] == "release"
    ]
    return [
        f"warning: {prefix}{plan.show(node)} lands in {own}:tail only because no lead: release node depends on it"
        for pr in plan.prs
        if releases and pr.key == f"{own}:tail"
        for node in pr.nodes
        if not any(
            plan.meta[a]["lead"] == "release" and plan.waves[a] >= max(releases)
            for a in plan.anc[node]
        )
    ]


def unordered_consumers(
    nodes: Mapping[str, Mapping[str, Any]],
    all_nodes: Mapping[str, Mapping[str, Any]],
    prefix: str = "",
) -> list[str]:
    """Warn of a consumer of a contract node's output with no depends path to its producer."""
    import focus

    return [
        f"warning: {prefix}{consumer_id} inputs '{name}' but does not depend on its producer {prefix if producer in nodes else ''}{producer}, and {prefix}{contract_id} is a contract node with no scope or test: make {prefix}{consumer_id} depend on {prefix if producer in nodes else ''}{producer}, or give {prefix}{contract_id} a scope and a test"
        for contract_id, contract in nodes.items()
        if contract["contract"]
        for name in contract["outputs"]
        for consumer_id, consumer in nodes.items()
        if name in consumer["inputs"]
        for producer, other in all_nodes.items()
        if name in other["outputs"]
        and producer not in {contract_id, consumer_id}
        and producer not in focus.ancestors(all_nodes, consumer_id)
    ]


def shared_file_edges(
    nodes: Mapping[str, Mapping[str, Any]],
    all_nodes: Mapping[str, Mapping[str, Any]],
    prefix: str = "",
) -> list[str]:
    """Warn of dependencies held only by a shared file that delay a node's wave."""
    import focus

    earliest = earliest_waves(nodes, all_nodes)
    return [
        f"warning: {prefix}{node_id} depends on {prefix}{dep} only through shared file {file}, which holds it to wave {earliest[node_id]} instead of {without}: drop the edge unless {prefix}{node_id} needs {prefix}{dep}'s change"
        for node_id, node in nodes.items()
        for dep in node["depends"]
        if (other := nodes.get(dep))
        and dep.rpartition("/")[0] == node_id.rpartition("/")[0]
        and not any(
            i.rpartition("/")[2].startswith("interface-") for i in (dep, node_id)
        )
        and (
            file := next(
                (
                    focus.scope_file(x)
                    for x in node["scope"]
                    for y in other["scope"]
                    if focus.scope_overlaps(focus.scope_file(x), focus.scope_file(y))
                ),
                "",
            )
        )
        and not (
            set(node["inputs"]) & set(other["outputs"])
            or set(node["deletes"]) & set(other["inputs"])
            or set(other["deletes"]) & set(node["inputs"])
        )
        and (
            without := 1
            + max(
                (earliest[d] for d in node["depends"] if d != dep and d in all_nodes),
                default=0,
            )
        )
        < earliest[node_id]
    ]


def add_parsers(add_cmd: Callable[[str, str], argparse.ArgumentParser]) -> None:
    """Add the prs command to focus.py."""
    parser = add_cmd(
        "prs",
        "Group nodes into PRs; --due prints the PRs to open and merge, --mark KEY open|merged records one, --check-title KEY TITLE checks a title",
    )
    parser.add_argument("--due", action="store_true")
    parser.add_argument("--mark", nargs=2, metavar=("KEY", "STATE"))
    parser.add_argument("--check-title", nargs=2, metavar=("KEY", "TITLE"))
    lead = add_cmd(
        "set-lead", "Set a node's lead: release (merge upstream first) or step"
    )
    lead.add_argument("id")
    lead.add_argument("value", choices=LEADS)
    add_cmd(
        "subject",
        "Print a node's commit subject: the stored one, else its type from scope",
    ).add_argument("node")


def set_lead(args: argparse.Namespace) -> None:
    """Record a node's lead value, refusing a done node."""
    import focus

    if focus.require_known_node(args.dir, args.id)[args.id]["stage"] == "done":
        raise SystemExit(f"'{args.id}' is done: its lead is fixed")
    focus.set_front_line(args.dir, args.id, "lead", args.value, "lead")


def subject(args: argparse.Namespace) -> None:
    """Print a node's stored subject, else '<type>(<dir>): <name>' from its scope."""
    import focus

    plan = Plan(focus, args.dir)
    key = args.node if plan.parent else full_id(args.node, plan.shown[0])
    if key not in plan.nodes:
        raise SystemExit(f"unknown node '{args.node}'")
    if stored := plan.meta[key]["subject"]:
        print(stored)
    elif kind := subject_type(plan.nodes[key]):
        dir_, _, name = key.partition("/")
        print(
            f"{kind}({dir_}): {name}"
            if "/" in args.node or plan.parent
            else f"{kind}: {args.node}"
        )
    else:
        raise SystemExit(f"{args.node}: no subject and no type from scope")


COMMANDS: dict[str, Callable[[argparse.Namespace], None]] = {
    "prs": run,
    "set-lead": set_lead,
    "subject": subject,
}
