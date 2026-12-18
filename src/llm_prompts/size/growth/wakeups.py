"""Measure lead turns and time from a CI failure to the lead's ``fork_resume`` call."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path  # ruff: ignore[typing-only-standard-library-import]
from statistics import mean, median

MARKERS = ("ci=fail", "CI failed")
WINDOW = 60


@dataclass(frozen=True)
class Wakeup:
    """One CI failure that reached a ``fork_resume`` call."""

    turns: int
    seconds: float


def _seconds(start: str, end: str) -> float:
    """Count the seconds between two ISO timestamps.

    Returns:
        The seconds, 0 where one does not parse.
    """
    try:
        return (
            datetime.fromisoformat(end) - datetime.fromisoformat(start)
        ).total_seconds()
    except ValueError:
        return 0.0


def _blocks(message: dict[str, object]) -> list[dict[str, object]]:
    """Collect the content blocks of a message.

    Returns:
        The blocks.
    """
    content = message.get("content")
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    if not isinstance(content, list):
        return []
    return [b for b in content if isinstance(b, dict)]


def _is_failure(message: dict[str, object]) -> bool:
    """Check whether a tool result reports a CI failure.

    Returns:
        True where it does.
    """
    if message.get("role") != "toolResult":
        return False
    text = " ".join(str(b.get("text", "")) for b in _blocks(message))
    return any(m in text for m in MARKERS)


def _resumes(message: dict[str, object]) -> bool:
    """Check whether an assistant message calls ``fork_resume``.

    Returns:
        True where it does, directly or in a script.
    """
    return message.get("role") == "assistant" and any(
        b.get("type") == "toolCall"
        and (
            b.get("name") == "fork_resume"
            or "fork_resume" in json.dumps(b.get("arguments"))
        )
        for b in _blocks(message)
    )


def wakeups(path: Path) -> list[Wakeup]:
    """Find each CI failure followed by a ``fork_resume`` call within ``WINDOW`` events.

    Returns:
        One wake-up per failure that reached a resume.
    """
    events: list[tuple[str, dict[str, object]]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        message = entry.get("message") if isinstance(entry, dict) else None
        if isinstance(message, dict):
            events.append((str(entry.get("timestamp", "")), message))
    found: list[Wakeup] = []
    for i, (start, message) in enumerate(events):
        if not _is_failure(message):
            continue
        turns = 0
        for stamp, later in events[i + 1 : i + 1 + WINDOW]:
            if later.get("role") == "assistant":
                turns += 1
            if _resumes(later):
                found.append(Wakeup(turns, _seconds(start, stamp)))
                break
    return found


def report(paths: list[Path]) -> str:
    """Summarise the wake-ups in session files or directories of ``*.jsonl`` files.

    Returns:
        A markdown summary of lead turns and seconds per CI failure.
    """
    files = [
        f for p in paths for f in (sorted(p.rglob("*.jsonl")) if p.is_dir() else [p])
    ]
    found = [w for f in files for w in wakeups(f)]
    if not found:
        return f"No CI-failure wake-ups reached a fork_resume, {len(files)} sessions."
    turns = [w.turns for w in found]
    secs = [w.seconds for w in found]
    return "\n".join(
        [
            f"CI wake-ups: {len(found)} resumed, {len(files)} sessions.",
            "",
            "| Measure | Median | Mean | Max |",
            "| --- | ---: | ---: | ---: |",
            f"| Lead turns | {median(turns):g} | {mean(turns):.1f} | {max(turns)} |",
            f"| Seconds | {median(secs):.0f} | {mean(secs):.0f} | {max(secs):.0f} |",
        ]
    )
