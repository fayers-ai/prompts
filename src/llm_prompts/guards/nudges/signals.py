from __future__ import annotations

import contextlib
import re

from cline_hooks.core.host.git import is_repo_root, run_git

from llm_prompts.guards.delegation.delegate_text import delegate_phrase

_COMMIT_REMINDER = (
    "COMMIT REMINDER: There are a large number of uncommitted changes. "
    "SHOULD commit your work now to keep changes manageable."
)
_COMMIT_LINE_THRESHOLD = 200

_RETRO_THRESHOLD = 5
_RETRO_REMINDER = (
    "You have completed {count} sessions since your last /retrospective. "
    "SHOULD run it to capture learnings across recent sessions."
)

_UNASKED_QUESTION_NUDGE = (
    "UNASKED QUESTION - USE THE ASK TOOL: This turn ends on a question, but no {tools} call ran. "
    "MUST ask the user through {tools}, or carry on without asking."
)
_TRAILING_MARKUP = " \t\r\n*_"

_DELEGATES_STOPPED_NUDGE = (
    "DELEGATES STOPPED: A subagent that was running when an earlier turn of yours ended went silent without finishing. "
    "MUST check that it reported back and finished its task, and restart it if it stopped early. "
    "If it reported, end the turn with no text."
)

_LATE_NIGHT_START = 22
_EARLY_MORNING_END = 6
_INFO_REMINDER_CHANCE = 0.05
_SIDE_REQUEST_REMINDER_CHANCE = 0.05

_DISMISSAL_PATTERNS: list[re.Pattern[str]] = [
    re.compile(p, re.IGNORECASE)
    for p in [
        r"\bpre-?existing (error|issue|bug|failure|problem)",
        r"\b(error|issue|bug|failure|problem) (is|was) pre-?existing\b",
        r"\bnot (caused|related to|introduced) by (my|this) (change|fix|commit|edit)",
        r"\bunrelated to (my|this|the current) change\b",
        r"\bnot something (i|we) (need|have) to fix\b",
        r"\bout of scope for this (change|fix|task)\b",
    ]
]

_DISMISSAL_NUDGE = (
    "DISMISSED ISSUE DETECTED: You described a problem as pre-existing/unrelated instead of "
    "fixing it. Unless the user has explicitly told you not to, MUST log a follow-up now "
    "(a {memory}TODO) so it isn't lost."
)

_CORRECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(p, re.IGNORECASE)
    for p in [
        r"\byou should\b",
        r"\bdon'?t\b",
        r"\bplease don'?t\b",
        r"\bstop doing\b",
        r"\bplease stop\b",
        r"\bstop it\b(?! from)",
        r"^\W*stop\W*$",
        r"\bfrom now on\b",
        r"\bin future\b",
        r"\bgoing forward\b",
        r"\bcorrection\b",
        r"\bwrong\b",
        r"\bthat'?s not\b",
        r"\bnot like that\b",
        r"\bwhy didn'?t you\b",
        r"\byou keep\b",
        r"\byou always\b",
        r"\byou never\b",
    ]
]

_INFO_PATTERNS: list[re.Pattern[str]] = [
    re.compile(p, re.IGNORECASE)
    for p in [
        r"\bactually\b",
        r"\bremember that\b",
        r"\balways\b",
        r"\bnever\b",
        r"\bprefer\b",
        r"\bi prefer\b",
        r"\bnote that\b",
        r"\bremember (to|this|that|how)\b",
    ]
]

_CORRECTION_REMINDER = (
    "CORRECTION DETECTED: The user is correcting your behavior. "
    "{memory}MUST apply it and reply briefly. "
    "MUST ask about a rule or skill change ONLY where the correction is a repeatable behaviour "
    "that would apply to every user."
)

_AGENT_NUDGE_REMINDER = (
    "FAN-OUT CHECK: {turns} turns in and subagent use is lagging behind this session's length. "
    "Where non-trivial work is left, MUST parallelise by sending it to {delegate} (research, independent edits, verification) "
    "rather than work sequentially."
)


def agent_nudge_reminder(turns: int) -> str | None:
    """Return the fan-out reminder for ``turns`` turns, or None where the session has no delegate."""
    delegate = delegate_phrase()
    return (
        _AGENT_NUDGE_REMINDER.format(turns=turns, delegate=delegate)
        if delegate
        else None
    )


_INFO_REMINDER = (
    "REMINDER: Persist to memory any new information, preferences or decisions."
)

_SIDE_REQUEST_REMINDER = "REMINDER: Track any untracked user side-request (task/ entity + checklist entry), per the todos rule."


_LATE_EARLY_WARNING = "You're working late/early. MUST double-check before committing or making major changes."


def _parse_diff_stat_line(line: str) -> int:
    """Extract inserted+deleted line count from a single git diff --stat output line.

    Args:
        line: A single line from git diff --stat output.

    Returns:
        Total line count for this stat line.
    """
    total = 0
    for part in line.split(","):
        stripped = part.strip()
        if "insertion" in stripped or "deletion" in stripped:
            with contextlib.suppress(ValueError, IndexError):
                total += int(stripped.split()[0])
    return total


def _get_diff_line_count(workspace_roots: list[str]) -> int:
    """Return total added+removed lines in the working tree of the first valid repo.

    Args:
        workspace_roots: Workspace root paths to search for a git repo.

    Returns:
        Total diff line count, or 0 if no repo or no diff.
    """
    for root in workspace_roots:
        diff = run_git(root, "diff", "--stat", "HEAD") if is_repo_root(root) else None
        if diff is not None:
            return sum(_parse_diff_stat_line(line) for line in diff.splitlines())
    return 0


def _contains_dismissal_signal(message: str) -> bool:
    """Check if the assistant's last message dismisses an issue instead of fixing it.

    Args:
        message: The assistant's last response text.

    Returns:
        True if the message matches any dismissal-signal pattern.
    """
    return any(pattern.search(message) for pattern in _DISMISSAL_PATTERNS)


def _contains_correction_signal(message: str) -> bool:
    """Check if a user message contains signals that the user is correcting behavior.

    Returns:
        True if the message matches any correction-signal pattern.
    """
    return any(pattern.search(message) for pattern in _CORRECTION_PATTERNS)


def _contains_info_signal(message: str) -> bool:
    """Check if a user message contains signals that new information should be persisted.

    Returns:
        True if the message matches any info-signal pattern.
    """
    return any(pattern.search(message) for pattern in _INFO_PATTERNS)
