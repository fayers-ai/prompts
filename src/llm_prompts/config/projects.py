"""Per-directory setting overrides from ``[projects."<path>"]`` in config.toml."""

from __future__ import annotations

from functools import cache
import operator
from pathlib import Path
from typing import Any

from llm_prompts.tools.setup import read_config

PROJECTS = "projects"
"""The table whose ``"<path>"`` subtables override settings for a directory tree."""


@cache
def _primary(directory: str) -> Path:
    from llm_prompts.guards.git_directory import checkout

    found = checkout(directory)
    if found is None or found[1] == found[2]:
        return Path(directory)
    toplevel, _, common = found
    return common.parent / Path(directory).relative_to(toplevel)


def project_path(path: str | Path) -> Path:
    """Return ``path`` resolved, mapped from a linked worktree to its main checkout."""
    target = Path(path).expanduser().resolve()
    existing = next(p for p in (target, *target.parents) if p.is_dir())
    return _primary(str(existing)) / target.relative_to(existing)


def project_overrides(config: dict[str, Any]) -> dict[Path, dict[str, Any]]:
    """Map each absolute ``[projects]`` key's directory to its per-project settings.

    Returns:
        Each key's resolved directory, with its settings by ``table.key``.
    """
    from .settings import SETTINGS

    names = {(s.table, s.key) for s in SETTINGS if s.per_project}
    projects = config.get(PROJECTS)
    overrides = {}
    for key, tables in (projects if isinstance(projects, dict) else {}).items():
        root = Path(key).expanduser()
        if not root.is_absolute() or not isinstance(tables, dict):
            continue
        overrides[root.resolve()] = {
            f"{table}.{name}": value
            for table, values in tables.items()
            if isinstance(values, dict)
            for name, value in values.items()
            if (table, name) in names
        }
    return overrides


def project_value(
    name: str, path: str | Path, config: dict[str, Any] | None = None
) -> bool | int | float | str | None:
    """Return ``name`` from the longest ``[projects]`` key holding ``path``, or None."""
    candidates = [
        (root, values[name])
        for root, values in project_overrides(
            read_config() if config is None else config
        ).items()
        if name in values
    ]
    if not candidates:
        return None
    target = project_path(path)
    matches = [
        (len(root.parts), value)
        for root, value in candidates
        if root == target or root in target.parents
    ]
    return max(matches, key=operator.itemgetter(0))[1] if matches else None


def project_entries(config: dict[str, Any]) -> list[tuple[str, str, Any]]:
    """Return each ``[projects]`` key with each ``table.key`` it sets and the value."""
    projects = config.get(PROJECTS)
    return [
        (key, f"{table}.{name}", value)
        for key, tables in (projects if isinstance(projects, dict) else {}).items()
        if isinstance(tables, dict)
        for table, values in tables.items()
        if isinstance(values, dict)
        for name, value in values.items()
    ]


def project_errors(config: dict[str, Any]) -> list[str]:
    """Return each problem in a parsed config's ``[projects]`` table."""
    from .settings import COUNTS, SETTINGS, at_least_one

    per_project = {f"{s.table}.{s.key}" for s in SETTINGS if s.per_project}
    errors = []
    for key, name, value in project_entries(config):
        label = f'{PROJECTS}."{key}".{name}'
        if name not in per_project:
            errors.append(f"{label} is not a per-project setting")
        elif name in COUNTS:
            try:
                at_least_one(label, value)
            except ValueError as error:
                errors.append(str(error))
    projects = config.get(PROJECTS)
    errors.extend(
        f'{PROJECTS}."{key}" must be an absolute path or start with ~'
        for key in (projects if isinstance(projects, dict) else {})
        if not Path(key).expanduser().is_absolute()
    )
    return errors
