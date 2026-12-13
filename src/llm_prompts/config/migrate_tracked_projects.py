"""Drop ``work.tracked_projects``, as the work watcher reads ``work.issue_repos``."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from llm_prompts.common.exit_reason import ExitReason
from llm_prompts.config.values.lists import as_list

if TYPE_CHECKING:
    from tomlkit.items import Table


def migrate_tracked_projects() -> list[str]:
    """Remove ``work.tracked_projects`` from ``config.toml``.

    Returns:
        A note for a removed non-empty list, after moving its projects into
        ``work.issue_repos``, or for a ``config.toml`` that changed
        while it was being written.
    """
    from llm_prompts.config.edit import load_doc, save_doc

    loaded = load_doc()
    work = cast("Table", loaded.doc.get("work", {}))
    if "tracked_projects" not in work:
        return []
    projects = as_list(work.pop("tracked_projects"))
    repos = as_list(work.get("issue_repos"))
    known = {repo.lower() for repo in repos}
    moved = [name for name in dict.fromkeys(projects) if name.lower() not in known]
    if moved:
        work["issue_repos"] = [*repos, *moved]
    try:
        save_doc(loaded)
    except ExitReason:
        return [
            (
                "config.toml changed while work.tracked_projects was removed, "
                "so it stays. Rerun install."
            )
        ]
    if not projects:
        return []
    note = (
        f"Removed work.tracked_projects ({', '.join(projects)}). The work watcher "
        "now flags tasks of a project named in work.issue_repos, or whose repo is."
    )
    if moved:
        note += f" Added {', '.join(moved)} to work.issue_repos."
    return [note]
