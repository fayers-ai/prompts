"""Drop ``work.afk_max_in_flight``: the AFK ask limit is now derived."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, cast

from llm_prompts.common.exit_reason import ExitReason

if TYPE_CHECKING:
    from tomlkit.items import Table

_DEFAULT_MAX_IN_FLIGHT = 3
_OLD_DEFAULT = 10


def _factor_for(old: int, base: int) -> float:
    """Return the shortest factor, from 2 decimals, whose limit is ``old``."""
    for places in range(2, 9):
        scale = 10**places
        factor = float(math.ceil(old * scale / base) / scale)
        if math.floor(base * factor) == old:
            return factor
    return float(old / base)


def _count(value: object, fallback: int) -> int:
    """Return ``value`` where it is a positive integer, else ``fallback``."""
    ok = isinstance(value, int) and not isinstance(value, bool) and value > 0
    return int(cast("int", value)) if ok else fallback


def _drop_project_values(projects: Table) -> list[str]:
    """Remove each project's ``work.afk_max_in_flight``.

    Returns:
        A note for each removed value.
    """
    notes: list[str] = []
    for path, entry in projects.items():
        table = cast("Table", entry.get("work", {})) if hasattr(entry, "get") else {}
        if "afk_max_in_flight" in table:
            old = table.pop("afk_max_in_flight")
            notes.append(
                f"Removed work.afk_max_in_flight ({old}) of project {path}. Its AFK "
                "ask limit is now work.max_in_flight times afk.limit_factor."
            )
    return notes


def migrate_afk_max_in_flight() -> list[str]:
    """Remove ``work.afk_max_in_flight`` from ``config.toml``.

    A global value that the factor does not already give sets
    ``afk.limit_factor`` where it is unset.

    Returns:
        A note for each removed value that changes the AFK ask limit or sits in
        a project, or for a ``config.toml`` that changed while it was written.
    """
    from llm_prompts.config.edit import load_doc, save_doc

    loaded = load_doc()
    notes: list[str] = []
    changed = False
    work = cast("Table", loaded.doc.get("work", {}))
    if "afk_max_in_flight" in work:
        changed = True
        old = _count(work.pop("afk_max_in_flight"), 0)
        base = _count(work.get("max_in_flight"), _DEFAULT_MAX_IN_FLIGHT)
        afk = cast("Table", loaded.doc.setdefault("afk", {}))
        factor = afk.get("limit_factor")
        have = (
            max(1, math.floor(base * factor))
            if isinstance(factor, int | float)
            else base
        )
        if old == _OLD_DEFAULT and factor is None:
            pass
        elif factor is None and old:
            new = _factor_for(old, base)
            afk["limit_factor"] = new
            notes.append(
                f"Removed work.afk_max_in_flight ({old}). The AFK ask limit is now "
                f"work.max_in_flight times afk.limit_factor. Set afk.limit_factor to "
                f"{new:g}, which also scales the fork and review limits."
            )
        elif old and have != old:
            notes.append(
                f"Removed work.afk_max_in_flight ({old}). The AFK ask limit is now "
                f"{have}, from work.max_in_flight times afk.limit_factor."
            )
        if not afk:
            del loaded.doc["afk"]
        if not work:
            del loaded.doc["work"]
    project_notes = _drop_project_values(cast("Table", loaded.doc.get("projects", {})))
    changed = changed or bool(project_notes)
    notes += project_notes
    if not changed:
        return []
    try:
        save_doc(loaded)
    except ExitReason:
        return [
            (
                "config.toml changed while work.afk_max_in_flight was removed, "
                "so it stays. Rerun install."
            )
        ]
    return notes
