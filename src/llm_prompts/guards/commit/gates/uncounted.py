"""uncounted test call helpers of the commit guard."""

from __future__ import annotations

from functools import partial
import json
import re
import shlex
import time
from typing import TYPE_CHECKING

from llm_prompts.guards.receipts import ReceiptStore, tree_fingerprint

if TYPE_CHECKING:
    from pathlib import Path

_RUN = "\0uncounted run"

BEFORE_RUN = "\0before run"

_STARTED = "\0started run"

_RUNNING_SECONDS = 1800

_clock = time.time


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


def _stamp(key: str, add: bool, old: str | None) -> str:
    """Return the stored start times with the key's time added or dropped."""
    times = {k: v for k, v in json.loads(old or "{}").items() if k != key}
    return json.dumps(times | {key: _clock()} if add else times)


def note_run(toplevel: Path, key: str, *, started: bool) -> None:
    """Record when a call began, or forget it where it finished."""
    ReceiptStore().update(toplevel, _STARTED, partial(_stamp, key, started))


def uncounted_text(
    receipts: ReceiptStore,
    toplevel: Path,
    fingerprints: list[str],
    command: list[str] | None,
) -> str:
    """Return the block text for the last uncounted call, or an empty string.

    Where a call of ``command`` started under half an hour ago and
    has no finish event, the text says it is still running instead.
    """
    if command and any(
        key.partition("\0")[2] == shlex.join(command)
        and _clock() - began < _RUNNING_SECONDS
        for key, began in json.loads(
            receipts.stored(toplevel, _STARTED) or "{}"
        ).items()
    ):
        return " A test call is still running, so it is not counted yet."
    if not receipts.fresh_all(toplevel, fingerprints, _RUN):
        return ""
    return f" The last test call the guard saw {receipts.stored(toplevel, _CALL)}"
