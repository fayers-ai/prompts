"""The ``[projects."<path>"]`` overrides of the settings editor."""

from __future__ import annotations

from typing import Any

import tomlkit
from tomlkit import TOMLDocument

from llm_prompts.config.projects import PROJECTS, project_entries, project_errors
from llm_prompts.config.settings import SETTINGS, Setting
from llm_prompts.config.values.lists import toml_value

Value = bool | int | float | str | list[str] | list[int] | None


Projects = dict[str, dict[Setting, Value]]


"""Each ``[projects]`` path with the per-project settings it sets."""

PER_PROJECT = [s for s in SETTINGS if s.per_project]
PATH_HINT = "~/path"


def plain(value: object) -> str:
    """Return ``value`` as the editor shows it, as the settings report does."""
    return toml_value(value)


def project_settings(config: dict[str, Any]) -> Projects:
    """Return each ``[projects]`` path with the per-project settings it sets."""
    projects = config.get(PROJECTS)
    found: Projects = {
        key: {} for key in (projects if isinstance(projects, dict) else {})
    }
    by_name = {f"{s.table}.{s.key}": s for s in PER_PROJECT}
    for key, name, value in project_entries(config):
        if name in by_name:
            found[key][by_name[name]] = value
    return found


def check_path(path: str, projects: Projects) -> None:
    """Check that ``path`` is a new absolute or ``~`` path.

    Raises:
        ValueError: When it is empty, listed, or relative.
    """
    if not path or path in projects or project_errors({PROJECTS: {path: {}}}):
        raise ValueError(
            "Enter a path that is not listed yet, absolute or starting with ~"
        )


def project_changes(
    before: Projects, after: Projects
) -> list[tuple[str, Setting | None, Value]]:
    """Return each removed path, with no setting, and each changed setting and value."""
    changes: list[tuple[str, Setting | None, Value]] = [
        (path, None, None) for path in before if path not in after
    ]
    for path, values in after.items():
        old = before.get(path, {})
        changes += [
            (path, s, values.get(s)) for s in PER_PROJECT if values.get(s) != old.get(s)
        ]
    return changes


def describe_project(path: str, setting: Setting | None, value: Value) -> str:
    """Return the review line of one project change."""
    head = f'{PROJECTS}."{path}"'
    if setting is None:
        return f"{head} removed"
    shown = "(global)" if value is None else plain(value)
    return f"{head}.{setting.table}.{setting.key} = {shown}"


def _put(tables: dict[str, Any], setting: Setting, value: Value) -> None:
    """Set or remove one setting in a path's tables, dropping its table when emptied.

    Raises:
        TypeError: When the setting's table under the path is not a table.
    """
    table = tables.get(setting.table)
    if value is None and not isinstance(table, dict):
        return
    if table is None:
        table = tables[setting.table] = tomlkit.table()
    if not isinstance(table, dict):
        raise TypeError(f'[{PROJECTS}."<path>".{setting.table}] must be a table')
    if value is not None:
        table[setting.key] = value
    elif table.pop(setting.key, None) is not None and not table:
        del tables[setting.table]


def apply_projects(doc: TOMLDocument, before: Projects, after: Projects) -> None:
    """Write the changes from ``before`` to ``after`` into ``doc``.

    Tables the changes empty are dropped.

    Raises:
        TypeError: When ``[projects]`` or one of its paths is not a table.
    """
    changes = project_changes(before, after)
    if not changes:
        return
    projects = doc.setdefault(PROJECTS, tomlkit.table(is_super_table=True))
    if not isinstance(projects, dict):
        raise TypeError(f"[{PROJECTS}] must be a table")
    for path, setting, value in changes:
        if setting is None:
            projects.pop(path, None)
            continue
        tables = projects.setdefault(path, tomlkit.table(is_super_table=True))
        if not isinstance(tables, dict):
            raise TypeError(f'[{PROJECTS}."{path}"] must be a table')
        _put(tables, setting, value)
        if not tables:
            del projects[path]
    if not projects:
        del doc[PROJECTS]
