"""The issue priority and effort scores. This module holds every weight."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable


@dataclass(frozen=True)
class Flag:
    """One priority flag: its name, weight and the definition shown to reporters."""

    name: str
    weight: float
    definition: str


KINDS = (
    Flag("Harm", 100, "It can destroy the user's work or data, or leak a secret."),
    Flag(
        "Stops sessions", 90, "It stops a session or the user's work from continuing."
    ),
    Flag("Breaks feature", 70, "A feature fails or gives wrong results."),
    Flag("User impacting", 60, "The user sees it, but the work goes on."),
    Flag("Costly", 50, "It wastes the user's money."),
    Flag("Slow", 40, "It makes a run take longer."),
    Flag("Slows development", 40, "It slows a PR down on its way to merge."),
    Flag(
        "Technical debt",
        25,
        "Use only when no other kind fits. The code works but is hard to change.",
    ),
)
MODIFIERS = (
    Flag("Every session", 1.5, "It hits every session, not only some."),
    Flag("No workaround", 1.5, "The user has no way around it."),
    Flag(
        "Rarely used",
        0.5,
        "The broken path is opt-in, part of one user's setup (a mod or overlay),"
        " or a rare path of a common tool. A feature only pi has is not rare.",
    ),
    Flag("Unproven", 0.6, "No one has shown the problem happens."),
)
FLAG_NAMES = tuple(flag.name for flag in (*KINDS, *MODIFIERS))
DEBT = "Technical debt"
SCALE = 100
BANDS = (("Urgent", 55.1), ("High", 39.3), ("Medium", 22.1), ("Low", 0.0))
ACTIVITY_PART = 1.0
AGE_DAYS, COMMENTS_FULL, REACTIONS_FULL, SEEN_FULL = 30, 5, 5, 5
BLOCK_STEP, BLOCK_MAX, PULL, BLOCKED_BY = 10, 30, 0.25, 0.7
SUB_SHARE, SUB_STEP = 0.25, 1
DEADLINE_BONUS, DEADLINE_DAYS = 30, 30
EFFORT_FACTORS = {"Low": 1.0, "Medium": 0.9, "High": 0.6}
UNSCORED_FACTOR = 0.9
EFFORT_FLAGS = (
    Flag(
        "Several areas", 1, "The body names 2+ repos to change and Open design is NO."
    ),
    Flag(
        "Design first",
        1,
        "Open design is NO and the body has an Open questions section"
        ' or a line starting "Open:".',
    ),
    Flag("Open design", 3, "The design is still open, so the size is unknown."),
    Flag(
        "Agent only",
        0,
        "No step needs the user: no open choice, no review only the user may give"
        " (review:human or review:other-human), no secret, no UI or login step,"
        " and no device or account the agent lacks.",
    ),
)
EFFORT_FLAG_NAMES = tuple(flag.name for flag in EFFORT_FLAGS)
OPEN_DESIGN = "Open design"
LINE_STEPS = ((100, 0), (400, 1))
LINES_OVER = 3
EFFORT_BANDS = (("High", 3), ("Medium", 1), ("Low", 0))


@dataclass(frozen=True)
class Facts:
    """What the score reads from an issue."""

    flags: frozenset[str]
    times_seen: int = 1
    age_days: float = 0
    comments: int = 0
    reactions: int = 0
    blocked_bases: tuple[float, ...] = ()
    blocked_by_open: bool = False
    related_bases: tuple[float, ...] = ()
    child_values: tuple[float, ...] = ()
    days_to_deadline: int | None = None
    effort: str | None = None
    lines: int | None = None
    effort_flags: frozenset[str] = frozenset()
    sub_efforts: tuple[str, ...] = ()


@dataclass(frozen=True)
class Score:
    """A raw score, its value from 0 to 100 and its band."""

    raw: float
    value: float
    band: str


def band(value: float) -> str:
    """Return the band name for a value from 0 to 100."""
    return next(name for name, floor in BANDS if value >= floor)


def top_kind(flags: Iterable[str]) -> str | None:
    """Return the heaviest kind flag, or None where there is none."""
    return next((flag.name for flag in KINDS if flag.name in flags), None)


def _check(flags: frozenset[str]) -> None:
    unknown = flags - set(FLAG_NAMES)
    if unknown:
        raise ValueError(f"Unknown priority flags: {', '.join(sorted(unknown))}")
    if {"Every session", "Rarely used"} <= flags:
        raise ValueError("Give Every session or Rarely used, not both.")
    if DEBT in flags and any(f.name in flags for f in KINDS if f.name != DEBT):
        raise ValueError(f"{DEBT} is only for an issue that fits no other kind.")


def base(flags: frozenset[str]) -> float:
    """Return the top kind weight times the modifiers.

    Raises:
        ValueError: When a flag is unknown or Technical debt has another kind.
    """
    _check(flags)
    kind = top_kind(flags)
    if kind is None:
        return 0
    result = next(f.weight for f in KINDS if f.name == kind)
    for flag in MODIFIERS:
        if flag.name in flags:
            result *= flag.weight
    return result


def activity(facts: Facts) -> float:
    """Return the activity term, up to 5 parts of ``ACTIVITY_PART``."""
    parts = (
        facts.age_days / AGE_DAYS,
        facts.comments / COMMENTS_FULL,
        facts.reactions / REACTIONS_FULL,
        (facts.times_seen - 1) / (SEEN_FULL - 1),
        1 if facts.effort == "Low" else 0,
    )
    return ACTIVITY_PART * sum(min(1.0, max(0.0, part)) for part in parts)


def deadline_bonus(days_to_deadline: int | None) -> float:
    """Return the Deadline term: full on the day, none ``DEADLINE_DAYS`` before."""
    if days_to_deadline is None:
        return 0
    return DEADLINE_BONUS * min(1.0, max(0.0, 1 - days_to_deadline / DEADLINE_DAYS))


def _raw(value: float) -> float:
    return -SCALE * math.log1p(-min(value, SCALE - 1e-9) / SCALE)


def _value(raw: float) -> float:
    return round(SCALE * (1 - math.exp(-raw / SCALE)), 1)


def sub_raw(child_values: tuple[float, ...]) -> float:
    """Return the highest sub-issue raw plus a capped share of the others."""
    raws = sorted((_raw(v) for v in child_values), reverse=True)
    return raws[0] + min(raws[0], SUB_SHARE * sum(raws[1:]))


def score(facts: Facts) -> Score:
    """Return the score of the facts.

    Raises:
        ValueError: When a flag is not one of ``FLAG_NAMES``.
    """
    own = base(facts.flags)
    top = max(own, sub_raw(facts.child_values)) if facts.child_values else own
    raw = top + activity(facts)
    raw += deadline_bonus(facts.days_to_deadline)
    raw += min(BLOCK_MAX, BLOCK_STEP * len(facts.blocked_bases))
    raw += PULL * max(0, max(facts.blocked_bases, default=0) - top)
    raw += PULL * max(0, max(facts.related_bases, default=0) - top)
    if facts.blocked_by_open:
        raw *= BLOCKED_BY
    if not facts.child_values:
        raw *= EFFORT_FACTORS.get(facts.effort or "", UNSCORED_FACTOR)
    value = _value(raw)
    return Score(raw, value, band(value))


def rank_key(
    value: float, effort_band: str | None, age_days: float, number: int
) -> tuple[float, int, float, int]:
    """Return the sort key that puts the first issue to work on first."""
    names = [name for name, _ in reversed(EFFORT_BANDS)]
    unscored = names.index("Medium")
    return (
        -value,
        names.index(effort_band) if effort_band in names else unscored,
        -age_days,
        number,
    )


def effort_points(facts: Facts) -> int:
    """Return the points behind the Effort band.

    That is the sum of the open sub-issue band floors plus a step for each
    sub-issue after the first, else the size points.

    Raises:
        ValueError: When a flag is unknown or Est lines is missing without Open design.
    """
    unknown = facts.effort_flags - set(EFFORT_FLAG_NAMES)
    if unknown:
        raise ValueError(f"Unknown effort flags: {', '.join(sorted(unknown))}")
    if facts.sub_efforts:
        floors = dict(EFFORT_BANDS)
        total = sum(floors[band] for band in facts.sub_efforts)
        return total + SUB_STEP * (len(facts.sub_efforts) - 1)
    if facts.lines is None and OPEN_DESIGN not in facts.effort_flags:
        raise ValueError(f'Give --lines unless the effort flag "{OPEN_DESIGN}" is set.')
    points = int(sum(f.weight for f in EFFORT_FLAGS if f.name in facts.effort_flags))
    if facts.lines is not None:
        points += next((p for cap, p in LINE_STEPS if facts.lines <= cap), LINES_OVER)
    return points


def effort(facts: Facts) -> str:
    """Return the Effort band of ``effort_points``."""
    points = effort_points(facts)
    return next(name for name, floor in EFFORT_BANDS if points >= floor)


START, END = "<!-- priority-rules:start -->", "<!-- priority-rules:end -->"


def rules_table() -> str:
    """Return the ranking rules as markdown, for the skill and the docs."""
    rows = ["| Flag | Effect |", "| --- | --- |"]
    rows += [f"| {f.name} | Kind, base {f.weight:g}. {f.definition} |" for f in KINDS]
    rows += [f"| {f.name} | Score x{f.weight:g}. {f.definition} |" for f in MODIFIERS]
    bands = ", ".join(f"{name} from {floor:g}" for name, floor in BANDS[:-1])
    notes = [
        (
            "Base is the top kind times the modifiers. Give Every session"
            " or Rarely used, not both."
        ),
        (
            f"Activity adds up to {5 * ACTIVITY_PART:g}: {ACTIVITY_PART:g}"
            f" each for age (full at {AGE_DAYS} days),"
            f" comments (full at {COMMENTS_FULL}),"
            f" reactions (full at {REACTIONS_FULL}),"
            f" Times seen (full at {SEEN_FULL}), Low Effort."
        ),
        f"Deadline adds up to {DEADLINE_BONUS} over {DEADLINE_DAYS} days.",
        (
            f"Blocking an open issue adds {BLOCK_STEP}, up to {BLOCK_MAX},"
            f" plus {PULL:.0%} of the gap to the top base it blocks."
        ),
        (
            f"A parent and its sub-issues each add {PULL:.0%} of the gap to the"
            " other's base."
        ),
        (
            "A parent's base is the larger of its own and its sub-issue score,"
            f" the top one plus {SUB_SHARE:.0%} of each other's, at most"
            " double the top. Effort does not scale a parent's score."
        ),
        f"An issue blocked by an open one scores x{BLOCKED_BY:g}.",
        "Effort scales the score: "
        + ", ".join(f"{k} x{v:g}" for k, v in EFFORT_FACTORS.items())
        + f", no Effort x{UNSCORED_FACTOR:g}.",
        (f"Score is {SCALE} x (1 - e^(-raw/{SCALE})). Bands: {bands}, else Low."),
        "Ties: lower Effort, then older, then lower number.",
        "Bots get no score. The triage app does.",
    ]
    effort_rows = ["| Effort flag | Effect |", "| --- | --- |"]
    effort_rows += [
        f"| {f.name} | Adds {f.weight:g}. {f.definition} |" for f in EFFORT_FLAGS
    ]
    low, mid, high = (floor for _, floor in reversed(EFFORT_BANDS))
    (small, _), (medium, _) = LINE_STEPS
    effort_notes = [
        (
            f"Est lines is the expected changed lines, all PRs. Up to {small}"
            f" adds {LINE_STEPS[0][1]}, up to {medium} adds {LINE_STEPS[1][1]},"
            f" over {medium} adds {LINES_OVER}."
        ),
        f"It is required unless {OPEN_DESIGN} is set.",
        (
            f"Points pick the Effort: {low} is Low, {mid} to {high - 1} is"
            f" Medium, {high} or more is High."
        ),
        (
            "A parent sums the band floors of its open sub-issues with an"
            f" Effort, plus {SUB_STEP} per extra one."
        ),
    ]
    return "\n".join([*rows, "", *notes, "", *effort_rows, "", *effort_notes])


def block() -> str:
    """Return the rules table between its markers."""
    return f"{START}\n{rules_table()}\n{END}"
