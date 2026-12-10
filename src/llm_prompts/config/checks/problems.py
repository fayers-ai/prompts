"""Find the problems in a parsed config file that the settings command reports."""

from __future__ import annotations

from typing import Any

from llm_prompts.config.projects import project_errors
from llm_prompts.config.settings import COUNTS, SETTINGS, at_least_one
from llm_prompts.config.values.lists import is_names, list_errors
from llm_prompts.pi.context_settings import context_errors, tuning_errors
from llm_prompts.tools.setup import config_errors


def _count_errors(config: dict[str, Any]) -> list[str]:
    errors = []
    for name in COUNTS:
        table_name, key = name.split(".")
        if table_name not in config:
            continue
        table = config[table_name]
        if not isinstance(table, dict):
            errors.append(f"[{table_name}] must be a table")
        elif key in table:
            try:
                at_least_one(name, table[key])
            except ValueError as error:
                errors.append(str(error))
    return errors


def _afk_factor_errors(config: dict[str, Any]) -> list[str]:
    table = config.get("afk")
    if not isinstance(table, dict) or "limit_factor" not in table:
        return []
    factor = table["limit_factor"]
    if isinstance(factor, bool) or not isinstance(factor, (int, float)) or factor <= 0:
        return [f"afk.limit_factor must be a number above 0, got {factor}"]
    return []


def config_problems(config: dict[str, Any]) -> list[str]:
    """Return every problem in a parsed config that the settings command reports."""
    from llm_prompts.pi.fork_limits import watcher_errors

    return (
        config_errors(config)
        + _count_errors(config)
        + list_errors(
            [
                f"{s.table}.{s.key}"
                for s in SETTINGS
                if isinstance(s.default, tuple) and is_names(list(s.default))
            ],
            config,
        )
        + _afk_factor_errors(config)
        + context_errors(config)
        + tuning_errors(config)
        + project_errors(config)
        + watcher_errors(config)
    )
