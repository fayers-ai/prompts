"""Plan and write only the dates of the open issues, from their stored scores."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from llm_prompts.issues.remote import writes
from llm_prompts.issues.remote.batch import (
    Writer,
    _dates,
    _days_taken,
    _recently_closed,
    rank,
)
from llm_prompts.issues.remote.single import read_stored_many

if TYPE_CHECKING:
    from datetime import date


def run(repos: list[str], today: date | None = None) -> list[str]:
    """Write the dates that change, planned from the stored scores of ``repos``.

    Scores no issue and sets no label. Writes Start date and Target date of the
    open issues, and Days taken of the recently closed ones.

    Returns:
        One line per issue whose dates were written.
    """
    today = today or datetime.now(UTC).date()
    ranked = rank(read_stored_many(repos))
    planned = _dates(ranked, today)
    writers: dict[str, Writer] = {}
    pending: list[tuple[str, list[dict[str, Any]]]] = []
    lines = []
    for item in [*ranked, *_recently_closed(repos, today)]:
        wanted: dict[str, Any] = (
            planned.get((item.repo, item.number), {})
            if item.node["closedAt"] is None
            else _days_taken(item)
        )
        owner = item.repo.partition("/")[0]
        if values := writers.setdefault(owner, Writer(owner)).changes(item, wanted):
            pending.append((item.node["id"], values))
            lines.append(f"{item.repo}#{item.number} dates")
    writes.set_many(pending)
    return lines
