"""Run several cheap-model agents on a rule and sample cases and compare them."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import json
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

Runner = Callable[[str, str], str]
"""Take the rule text and one case input. Return the agent's raw reply."""

SYSTEM = (
    "You apply a rule to one case. "
    "Use only the rule below and the case you are given.\n"
    "Reply with a first line `VERDICT: <your result>`. "
    "Keep it short, with no explanation.\n"
    "If any wording of the rule was unclear or open to more than one reading, "
    "add a line `UNCLEAR: <the wording and why>`.\n\nRule:\n"
)

_VERDICT = re.compile(r"^\s*VERDICT:\s*(.*?)\s*$", re.IGNORECASE | re.MULTILINE)
_UNCLEAR = re.compile(r"^\s*UNCLEAR:\s*(.*?)\s*$", re.IGNORECASE | re.MULTILINE)


@dataclass(frozen=True)
class Case:
    """A sample input and the result the rule should give for it."""

    id: str
    input: str
    expected: str


@dataclass(frozen=True)
class Reply:
    """One agent's parsed answer."""

    verdict: str
    unclear: str = ""


@dataclass(frozen=True)
class Disagreement:
    """A case where agents differ from each other or from the expected result."""

    case: Case
    verdicts: list[str]


@dataclass
class Report:
    """The gate result for one rule."""

    disagreements: list[Disagreement] = field(default_factory=list)
    unclear: list[tuple[str, str]] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        """Whether all agents agreed with each other and with every expected result."""
        return not self.disagreements and not self.unclear

    def render(self) -> str:
        """Return the report as text.

        Returns:
            One line per disagreement and unclear note, then PASS or FAIL.
        """
        lines = [
            f"DISAGREE {item.case.id}: expected {item.case.expected!r}, "
            f"agents said {[v or '(no verdict)' for v in item.verdicts]}"
            for item in self.disagreements
        ]
        lines += [f"UNCLEAR {case_id}: {note}" for case_id, note in self.unclear]
        lines.append("PASS" if self.passed else "FAIL")
        return "\n".join(lines)


def _norm(text: str) -> str:
    return " ".join(text.casefold().split())


def parse_reply(text: str) -> Reply:
    """Parse an agent reply.

    Returns:
        The verdict, empty when the reply has no ``VERDICT:`` line, and any note.
    """
    verdict = _VERDICT.search(text)
    unclear = _UNCLEAR.search(text)
    return Reply(verdict[1] if verdict else "", unclear[1] if unclear else "")


def load_cases(path: Path) -> list[Case]:
    """Read cases from a JSON list, or an object with a ``cases`` list.

    Each case has a string id, input and expected.

    Returns:
        The cases.

    Raises:
        ValueError: The file holds no cases.
        TypeError: A case is not an object or lacks a string field.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("cases")
    if not isinstance(data, list) or not data:
        raise ValueError(f"{path}: expected a non-empty list of cases")
    cases = []
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise TypeError(f"{path}: case {index} is not an object")
        for key in ("id", "input", "expected"):
            if not isinstance(item.get(key), str):
                raise TypeError(f"{path}: case {index} needs a string {key!r}")
        cases.append(Case(item["id"], item["input"], item["expected"]))
    return cases


def run_gate(rule: str, cases: list[Case], runner: Runner, agents: int = 3) -> Report:
    """Run ``agents`` agents on each case.

    Returns:
        The disagreements and unclear notes.
    """
    report = Report()
    with ThreadPoolExecutor(max_workers=max(1, agents)) as pool:
        for case in cases:
            futures = [pool.submit(runner, rule, case.input) for _ in range(agents)]
            replies = [parse_reply(f.result()) for f in futures]
            verdicts = [r.verdict for r in replies]
            if any(_norm(v) != _norm(case.expected) for v in verdicts):
                report.disagreements.append(Disagreement(case, verdicts))
            report.unclear.extend((case.id, r.unclear) for r in replies if r.unclear)
    return report
