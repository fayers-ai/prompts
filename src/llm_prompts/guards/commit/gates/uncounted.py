"""uncounted test call helpers of the commit guard."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from llm_prompts.guards.receipts import ReceiptStore, tree_fingerprint

if TYPE_CHECKING:
    from pathlib import Path

_RUN = "\0uncounted run"


_CALL = "\0uncounted call"

_CD_PREFIX = re.compile(r"^\s*(?:cd\s+(?:'[^']*'|\"[^\"]*\"|[^\s;&|]+)\s*&&\s*)+")


def note_uncounted(
    toplevel: Path, line: str, command: list[str], unchained: re.Pattern[str]
) -> None:
    """Remember a passing call that names the test command but did not count."""
    named = r"\s+".join(map(re.escape, command))
    if not re.search(rf"(?<![\w-]){named}(?![\w-])", line):
        return
    rest = _CD_PREFIX.sub("", line)
    after = re.split(rf"(?<![\w-]){named}(?![\w-])", rest, maxsplit=1)[1].strip()
    exit_echo = re.search(r";\s*echo\b[^;&\n]*$", after)
    redirected = bool(re.search(r">\s*\S", rest))
    checked = rest[: rest.rfind(";")] if exit_echo and redirected else rest
    reason = (
        "piped"
        if "|" in line
        else "not redirected to a file"
        if exit_echo and not redirected
        else "chained with other steps"
        if unchained.search(checked) or "&&" in checked
        else "not a test recipe"
        if after and not after.startswith(("-", ";"))
        else "not the exact test command"
    )
    receipts = ReceiptStore()
    receipts.record(toplevel, f"`{line}` did not count: it was {reason}.", _CALL)
    receipts.record(toplevel, tree_fingerprint(toplevel), _RUN)


def uncounted_text(
    receipts: ReceiptStore, toplevel: Path, fingerprints: list[str]
) -> str:
    """Return the block text naming the last uncounted call, or an empty string."""
    if not receipts.fresh_all(toplevel, fingerprints, _RUN):
        return ""
    return f" The last test call the guard saw {receipts.stored(toplevel, _CALL)}"
