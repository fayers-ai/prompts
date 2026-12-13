"""Move the old flat watcher settings of ``config.toml`` under ``[watcher]``."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from llm_prompts.common.exit_reason import ExitReason

if TYPE_CHECKING:
    from tomlkit import TOMLDocument
    from tomlkit.items import Table

MOVED_KEYS = {
    "work.watcher_dry_run": "watcher.work_dry_run",
    "memory.watcher_claude_model": "watcher.claude_model",
    "pi.watcher_extensions": "watcher.extensions",
    "memory.watcher": "watcher.memory",
    "memory.watcher_model": "watcher.memory_model",
    "memory.watcher_budget_usd": "watcher.memory_budget_usd",
    "memory.distill": "watcher.distill",
    "memory.distill_budget_usd": "watcher.distill_budget_usd",
}
"""Each old key outside the four per-watcher groups, with its ``[watcher]`` key."""

for _name in ("maintenance", "frustration", "agreeability", "work"):
    for _suffix in ("", "_model", "_budget_usd"):
        MOVED_KEYS[f"{_name}.watcher{_suffix}"] = f"watcher.{_name}{_suffix}"

MEMORY_COPIES = {
    "memory_model": "maintenance_model",
    "memory_budget_usd": "maintenance_budget_usd",
}
"""Each ``[watcher]`` key that a ``suggest`` config copies from a maintenance key."""


def _table(doc: TOMLDocument, name: str) -> Table:
    import tomlkit

    if name not in doc:
        doc[name] = tomlkit.table()
    return cast("Table", doc[name])


def _move_keys(doc: TOMLDocument) -> list[str]:
    notes = []
    for old, new in MOVED_KEYS.items():
        table, key = old.split(".")
        if table not in doc or key not in doc[table]:
            continue
        target, name = new.split(".")
        current = doc.get(target, {})
        if name not in current:
            _table(doc, target)[name] = doc[table][key]
            notes.append(f"Moved {old} to {new}.")
        elif current[name] != doc[table][key]:
            notes.append(f"{old} ignored, config.toml {new} wins.")
        del doc[table][key]
    return notes


def _fold_memory_chain(doc: TOMLDocument) -> list[str]:
    if doc.get("maintenance", {}).get("watcher_memories") != "suggest":
        return []
    notes = []
    memory = _table(doc, "watcher")
    if "memory" not in memory:
        memory["memory"] = True
        notes.append("Set watcher.memory from maintenance.watcher_memories.")
    for key, source in MEMORY_COPIES.items():
        if key not in memory and source in doc.get("watcher", {}):
            memory[key] = doc["watcher"][source]
            notes.append(f"Copied watcher.{source} to watcher.{key}.")
    return notes


def _move_custom(doc: TOMLDocument) -> list[str]:
    if "watchers" not in doc:
        return []
    note = "Moved [[watchers]] to [[watcher.custom]]."
    if "custom" in doc.get("watcher", {}):
        note = "[[watchers]] ignored, config.toml [[watcher.custom]] wins."
    else:
        _table(doc, "watcher")["custom"] = doc["watchers"]
    del doc["watchers"]
    return [note]


def migrate_watcher_settings() -> list[str]:
    """Move each old watcher key of ``config.toml`` to its ``[watcher]`` key.

    A key moves only where the new key is unset. Each old key is then removed.
    ``maintenance.watcher_memories = "suggest"`` also sets an unset ``watcher.memory``
    to true. It copies the maintenance watcher's model and budget to an unset
    ``watcher.memory_model`` and ``watcher.memory_budget_usd``.
    The ``[[watchers]]`` entries move to ``[[watcher.custom]]``.

    Returns:
        A note for each key moved or ignored, or for a ``config.toml`` that changed
        while it was being written.
    """
    from llm_prompts.config.edit import load_doc, save_doc

    loaded = load_doc()
    doc = loaded.doc
    notes = [*_move_keys(doc), *_fold_memory_chain(doc), *_move_custom(doc)]
    if not notes:
        return []
    try:
        save_doc(loaded)
    except ExitReason:
        return [
            (
                "config.toml changed while the watcher settings moved, "
                "so they did not move. Rerun install."
            )
        ]
    return notes
