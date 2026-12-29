"""Find the problems in a parsed config file that the settings command reports."""

from __future__ import annotations

from typing import Any

from llm_prompts.config.projects import project_errors
from llm_prompts.config.settings import COUNTS, SETTINGS, at_least_one
from llm_prompts.config.values.lists import list_errors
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


def config_problems(config: dict[str, Any]) -> list[str]:
    """Return every problem in a parsed config that the settings command reports."""
    return (
        config_errors(config)
        + _count_errors(config)
        + list_errors(
            [f"{s.table}.{s.key}" for s in SETTINGS if isinstance(s.default, tuple)],
            config,
        )
        + project_errors(config)
    )
