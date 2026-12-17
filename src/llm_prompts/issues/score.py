"""The issue priority score. This module holds every weight."""

from __future__ import annotations

from dataclasses import dataclass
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
    Flag("Costly", 50, "It wastes the user's tokens, time or money."),
    Flag("Slows merge flow", 30, "It slows a PR down on its way to merge."),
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
)
FLAG_NAMES = tuple(flag.name for flag in (*KINDS, *MODIFIERS))
EXTRA_KIND = 10
SEEN_STEP, SEEN_MAX = 0.1, 2.0
BLOCK_STEP, BLOCK_MAX, EXTERNAL, OPEN_PR = 10, 30, 20, 20
BANDS = (("Urgent", 0.8), ("High", 0.5), ("Medium", 0.25), ("Low", 0.0))


@dataclass(frozen=True)
class Facts:
    """What the score reads from an issue."""

    flags: frozenset[str]
    times_seen: int = 1
    blocking_open: int = 0
    external: bool = False
    open_pr: bool = False


@dataclass(frozen=True)
class Score:
    """A raw score, its value capped at 1 after dividing by 100, and its band."""

    raw: float
    normalised: float
    band: str


def band(normalised: float) -> str:
    """Return the band name for a normalised score."""
    return next(name for name, floor in BANDS if normalised >= floor)


def top_kind(flags: Iterable[str]) -> str | None:
    """Return the heaviest kind flag, or None where there is none."""
    return next((flag.name for flag in KINDS if flag.name in flags), None)


def score(facts: Facts) -> Score:
    """Return the score of the facts.

    Raises:
        ValueError: When a flag is not one of ``FLAG_NAMES``.
    """
    unknown = facts.flags - set(FLAG_NAMES)
    if unknown:
        raise ValueError(f"Unknown priority flags: {', '.join(sorted(unknown))}")
    kinds = sorted(
        (flag.weight for flag in KINDS if flag.name in facts.flags), reverse=True
    )
    raw = kinds[0] + EXTRA_KIND * (len(kinds) - 1) if kinds else 0
    for flag in MODIFIERS:
        if flag.name in facts.flags:
            raw *= flag.weight
    raw *= min(SEEN_MAX, 1 + SEEN_STEP * (max(facts.times_seen, 1) - 1))
    raw += min(BLOCK_MAX, BLOCK_STEP * facts.blocking_open)
    raw += EXTERNAL * facts.external + OPEN_PR * facts.open_pr
    normalised = min(1.0, raw / 100)
    return Score(raw, normalised, band(normalised))


START, END = "<!-- priority-rules:start -->", "<!-- priority-rules:end -->"


def rules_table() -> str:
    """Return the ranking rules as markdown, for the skill and the docs."""
    rows = ["| Flag | Effect |", "| --- | --- |"]
    rows += [f"| {f.name} | Kind, base {f.weight:g}. {f.definition} |" for f in KINDS]
    rows += [f"| {f.name} | Score x{f.weight:g}. {f.definition} |" for f in MODIFIERS]
    bands = ", ".join(f"{name} from {floor:g}" for name, floor in BANDS[:-1])
    notes = [
        f"The base is the top kind plus {EXTRA_KIND} per extra kind.",
        f"Each sighting after the first adds {SEEN_STEP:g}, up to x{SEEN_MAX:g}.",
        f"Blocking an open issue adds {BLOCK_STEP}, up to {BLOCK_MAX}.",
        f"An external reporter adds {EXTERNAL}. An open linked PR adds {OPEN_PR}.",
        f"The score over 100, capped at 1, picks the band: {bands}, else Low.",
    ]
    return "\n".join([*rows, "", *notes])


def block() -> str:
    """Return the rules table between its markers."""
    return f"{START}\n{rules_table()}\n{END}"
