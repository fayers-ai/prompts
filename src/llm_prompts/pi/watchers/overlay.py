"""Overlay ``watchers.toml`` entries merged into the ``[[watcher.custom]]`` config."""

from __future__ import annotations

import tomllib
from typing import Any

from llm_prompts.common.console import log
from llm_prompts.guards.push.submission import prompt_roots


def custom_entries(config: dict[str, Any]) -> list[Any]:
    """Return the ``[[watcher.custom]]`` value of a parsed config.

    An unset value is an empty list.
    """
    table = config.get("watcher", {})
    return table.get("custom", []) if isinstance(table, dict) else []


def with_overlay_watchers(config: dict[str, Any]) -> dict[str, Any]:
    """Return the config with each overlay's ``watchers.toml`` entries first.

    An entry whose name the config or an earlier overlay already uses is skipped,
    so the user's ``config.toml`` wins. Each entry is checked after the entries
    kept before it, so its ``after`` may name one of them.
    """
    from llm_prompts.pi.fork_limits import watcher_errors

    entries = (
        [*custom_entries(config)] if isinstance(custom_entries(config), list) else None
    )
    if entries is None:
        return config
    names = {each.get("name") for each in entries if isinstance(each, dict)}
    added: list[dict[str, Any]] = []
    for root in prompt_roots()[:-1]:
        try:
            text = (root / "watchers.toml").read_text(encoding="utf-8")
            found = tomllib.loads(text).get("watchers", [])
        except (OSError, tomllib.TOMLDecodeError) as error:
            if not isinstance(error, FileNotFoundError):
                log("warn", f"{root / 'watchers.toml'} skipped: {error}")
            continue
        for entry in found if isinstance(found, list) else []:
            if problems := watcher_errors({"watcher": {"custom": [*added, entry]}}):
                log("warn", f"{root / 'watchers.toml'}: {'; '.join(problems)}")
            elif entry["name"] not in names:
                names.add(entry.get("name"))
                added.append(entry)
    return (
        {
            **config,
            "watcher": {**config.get("watcher", {}), "custom": [*added, *entries]},
        }
        if added
        else config
    )
