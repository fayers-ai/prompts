"""Split the context a pi session sends to the model by source, across sessions."""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path  # ruff: ignore[typing-only-standard-library-import]


def _text(content: object) -> int:
    """Count the characters of a message content, a string or a list of blocks.

    Returns:
        The character count.
    """
    if isinstance(content, str):
        return len(content)
    if not isinstance(content, list):
        return 0
    return sum(
        len(str(b.get("text") or b.get("thinking") or json.dumps(b.get("arguments"))))
        for b in content
        if isinstance(b, dict)
    )


def _source(entry: dict[str, object]) -> tuple[str, int] | None:
    """Name the source of an entry and its size.

    Returns:
        The source and size, or None where the model never sees the entry.
    """
    kind = entry.get("type")
    if kind == "custom_message":
        return f"note:{entry.get('customType')}", _text(entry.get("content"))
    message = entry.get("message")
    if kind != "message" or not isinstance(message, dict):
        return None
    role = str(message.get("role"))
    if role == "toolResult":
        role = f"result:{message.get('toolName')}"
    return role, _text(message.get("content"))


def split_session(path: Path) -> dict[str, int]:
    """Sum the characters each source adds to the context in one session file.

    Returns:
        The characters per source.
    """
    sizes: Counter[str] = Counter()
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        found = _source(entry) if isinstance(entry, dict) else None
        if found:
            sizes[found[0]] += found[1]
    return dict(sizes)


def summarise(paths: list[Path], top: int = 25) -> str:
    """Sum the split over the session files.

    Returns:
        A markdown table of the largest sources.
    """
    total: Counter[str] = Counter()
    for path in paths:
        total.update(split_session(path))
    grand = sum(total.values()) or 1
    rows = [
        f"| {name} | {size} | {size * 100 // grand}% |"
        for name, size in total.most_common(top)
    ]
    head = f"Context growth by source, {len(paths)} sessions, {grand} chars."
    return "\n".join(
        [head, "", "| Source | Chars | Share |", "| --- | ---: | ---: |", *rows]
    )


def report(paths: list[Path]) -> str:
    """Summarise session files, expanding each directory to its ``*.jsonl`` files.

    Returns:
        A markdown table of the largest sources.
    """
    files = [
        f for p in paths for f in (sorted(p.rglob("*.jsonl")) if p.is_dir() else [p])
    ]
    return summarise(files)
