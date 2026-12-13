"""Fold ``work.issue_repos`` and ``work.tracked_projects`` into ``work.own_repos``."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

from llm_prompts.common.exit_reason import ExitReason
from llm_prompts.config.values.lists import as_list
from llm_prompts.config.values.repos import is_own

if TYPE_CHECKING:
    from tomlkit.items import Table

_SLUG = re.compile(r"[\w-]+/[\w.-]+")


def migrate_own_repos() -> list[str]:
    """Remove ``work.issue_repos`` and ``work.tracked_projects`` from ``config.toml``.

    Never adds to ``work.own_repos``, which grants write access and is the user's
    to change.

    Returns:
        A note listing removed entries that no ``work.own_repos`` pattern matches,
        or for a
        ``config.toml`` that changed while it was being written.
    """
    from llm_prompts.config.edit import load_doc, save_doc

    loaded = load_doc()
    work = cast("Table", loaded.doc.get("work", {}))
    retired = [key for key in ("issue_repos", "tracked_projects") if key in work]
    if not retired:
        return []
    entries = [item for key in retired for item in as_list(work.pop(key))]
    own = as_list(work.get("own_repos"))
    unmatched = [
        entry
        for entry in dict.fromkeys(entries)
        if not is_own(f"github.com/{entry}" if _SLUG.fullmatch(entry) else entry, own)
    ]
    try:
        save_doc(loaded)
    except ExitReason:
        return [
            (
                f"config.toml changed while work.{' and work.'.join(retired)} "
                "was removed, so it stays. Rerun install."
            )
        ]
    if not unmatched:
        return []
    return [
        (
            f"Removed work.{' and work.'.join(retired)}. These entries are not in "
            f"work.own_repos: {', '.join(unmatched)}. Add the ones you own to "
            "work.own_repos."
        )
    ]
