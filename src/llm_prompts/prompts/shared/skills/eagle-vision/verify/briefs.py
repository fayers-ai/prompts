"""The lint-briefs command of focus.py: flag node briefs a builder cannot act on."""

from __future__ import annotations

from pathlib import Path
import re
import sys
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable, Mapping

SECTIONS = ("In", "Out", "Accept")
MAX_CRITERIA = 8
CODE_RE = re.compile(r"```.*?```|`[^`\n]*`", re.DOTALL)
FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
CRITERION_RE = re.compile(r"^\s*(?:[-*]|\d+[.)])\s+(.*)")
IF_THEN_RE = re.compile(r"^(?:[*_]{2})?if\b.*\bthen\b", re.IGNORECASE)
AUX = (
    "is|are|was|were|has|have|had|does|do|did|"
    "can|could|will|would|should|must|may|might"
)
BARE_THIS = rf"this(?=\s*(?:[,;:!?)]|\.(?:\s|$)|$)|\s+(?:(?:{AUX})\b|\w*[^\Wsui]s\b))"
WORD_FLAGS = (
    (
        re.compile(
            rf"(?:^[\s*\d.)-]*|[.!?:]\s+|\bif\s+)(?:it(?![\w./-])|{BARE_THIS})",
            re.IGNORECASE,
        ),
        "bare 'it' or 'this'",
    ),
    (re.compile(r"(?<![\w./-])now(?![\w./-])", re.IGNORECASE), "the word 'now'"),
)


def node_sections(text: str) -> dict[str, str]:
    """The sections of a node file."""
    import focus

    body = focus.parse_node_file(text)[1]
    return {name: text.strip() for name, text in focus.parse_sections(body).items()}


def load_briefs(
    base: Path,
) -> tuple[list[str], Mapping[str, Mapping[str, Any]], dict[str, dict[str, str]]]:
    """The keys to lint, every node of the plan and sibling dirs, and their sections."""
    import focus

    plans = focus.child_plans(base)
    group = plans or [
        base,
        *(c for c in focus.child_plans(base.resolve().parent) if c.name != base.name),
    ]
    nodes = focus.load_children(group)
    sections = {
        key: node_sections(focus.find_node_path(group[0], key).read_text())
        for key in nodes
    }
    targets = {p.name for p in plans or [base]}
    return sorted(k for k in nodes if k.partition("/")[0] in targets), nodes, sections


def prose(sections: dict[str, str]) -> str:
    """The Accept text without fenced code."""
    return FENCE_RE.sub("", sections.get("Accept", ""))


def section_problems(sections: dict[str, str]) -> list[str]:
    """Flags for missing sections and for the criteria."""
    problems = [f"missing {s} section" for s in SECTIONS if not sections.get(s)]
    criteria = [
        m.group(1)
        for line in CODE_RE.sub("", sections.get("Accept", "")).splitlines()
        if (m := CRITERION_RE.match(line))
    ]
    if len(criteria) > MAX_CRITERIA:
        problems.append(f"more than {MAX_CRITERIA} criteria ({len(criteria)})")
    problems += [
        f"criterion not in 'If ... then' form: {c}"
        for c in criteria
        if not IF_THEN_RE.match(c)
    ]
    for pattern, label in WORD_FLAGS:
        line = next(
            (
                x.strip()
                for x in prose(sections).splitlines()
                if pattern.search(CODE_RE.sub("", x))
            ),
            "",
        )
        if line:
            problems.append(f"{label}: {line}")
    return problems


def link_problems(
    key: str, nodes: Mapping[str, Mapping[str, Any]], root: Path
) -> list[str]:
    """Flags for an unfed input and a scope path neither real nor created."""
    import focus

    above = focus.ancestors(nodes, key)
    given = {o for a in above for o in nodes[a]["outputs"]}
    problems = [
        f"input '{name}' is output by no dependency"
        for name in nodes[key]["inputs"]
        if name not in given
    ]
    created = [s for a in above for s in nodes[a]["scope"]]
    for path in nodes[key]["scope"]:
        target = focus.scope_file(path)
        parent = Path(target).parent.as_posix()
        top = target.split("/")[0]
        if not (
            (root / target).exists()
            or (root / parent).exists()
            or ("/" in target and (root / top).is_dir())
            or any(
                c.rstrip("/") == target or c.startswith(parent + "/") for c in created
            )
        ):
            problems.append(
                f"scope path '{path}' is not real and not created by the plan"
            )
    return problems


def node_problems(
    key: str,
    nodes: Mapping[str, Mapping[str, Any]],
    sections: dict[str, dict[str, str]],
    root: Path,
) -> list[str]:
    """Flags for one brief. A contract node never builds, so only its Out counts."""
    if nodes[key]["contract"]:
        return [] if sections[key].get("Out") else ["missing Out section"]
    return [*section_problems(sections[key]), *link_problems(key, nodes, root)]


def run_lint(base: Path, root: Path) -> int:
    """Print each flagged brief's problems, returning 1 if any."""
    keys, nodes, sections = load_briefs(base)
    found = [
        f"{key}: {problem}"
        for key in keys
        for problem in node_problems(key, nodes, sections, root)
    ]
    print("\n".join(found) or "lint-briefs ok")
    return 1 if found else 0


def add_parsers(add_cmd: Callable[[str, str], argparse.ArgumentParser]) -> None:
    """Add the lint-briefs command to focus.py."""
    add_cmd(
        "lint-briefs",
        "Flag node briefs with missing sections, bad criteria, vague words, "
        "an unfed input or an unreal scope path",
    ).add_argument("--root", type=Path, default=Path())


COMMANDS: dict[str, Callable[[argparse.Namespace], None]] = {
    "lint-briefs": lambda a: sys.exit(run_lint(a.dir, a.root)),
}
