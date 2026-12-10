"""The ``[[tools]]`` and ``[[plugins]]`` rows of the settings editor."""

from __future__ import annotations

import re
from typing import Any, NamedTuple

import tomlkit
from tomlkit import TOMLDocument
from tomlkit.exceptions import TOMLKitError
from tomlkit.items import Table

from llm_prompts.config.checks.problems import config_problems
from llm_prompts.tools.setup import config_errors


class Field(NamedTuple):
    """One string field of a ``[[tools]]`` or ``[[plugins]]`` entry."""

    key: str
    hint: str
    is_list: bool = False
    is_table: bool = False


ENTRY_FIELDS = {
    "tools": (
        Field("name", "name"),
        Field("source", "git URL or local path"),
        Field("ref", "latest release (default)"),
        Field("test", "test command (local path only)"),
        Field("extras", "none (default)", is_list=True),
    ),
    "plugins": (
        Field("name", "name"),
        Field("source", "git URL"),
        Field("command", "or a command that prints a skill with --skill"),
        Field("description", "skill description when the command gives none"),
        Field("ref", "default branch (default)"),
        Field("skills", "all skills (default)", is_list=True),
        Field(
            "frontmatter_overrides",
            'none (default), e.g. skill = {key = "value"}',
            is_table=True,
        ),
    ),
}


Row = tuple[int | None, dict[str, str]]


"""An entry's index in the loaded file (None for a new one) and its field texts."""


def field_text(entry: dict[str, Any], field: Field) -> str:
    """Return the editor text of one field of an entry, empty when unset."""
    value = entry.get(field.key)
    if value is None:
        return ""
    if field.is_list and isinstance(value, list):
        return ", ".join(map(str, value))
    if field.is_table and isinstance(value, dict):
        table = tomlkit.inline_table()
        table.update(tomlkit.item(value).unwrap())
        return table.as_string()[1:-1].strip()
    return str(value)


def rows(config: dict[str, Any], table: str) -> list[Row] | None:
    """Return the rows of ``table``'s entries, or None when it is not a table list."""
    entries = config.get(table, [])
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        return None
    return [
        (index, {field.key: field_text(entry, field) for field in ENTRY_FIELDS[table]})
        for index, entry in enumerate(entries)
    ]


def _put_field(entry: dict[str, Any], field: Field, text: str) -> None:
    """Set one field of an entry from its editor text, removing it when empty.

    Raises:
        ValueError: When a table field's text is not TOML key = value pairs.
    """
    if not text:
        entry.pop(field.key, None)
    elif field.is_list:
        entry[field.key] = [s.strip() for s in text.split(",") if s.strip()]
    elif field.is_table:
        try:
            entry[field.key] = tomlkit.parse(f"v = {{{text}}}")["v"].unwrap()
        except TOMLKitError:
            raise ValueError(f"{field.key} must be TOML key = value pairs") from None
    else:
        entry[field.key] = text


def apply_rows(doc: TOMLDocument, table: str, rows: list[Row]) -> None:
    """Replace ``table``'s entries in ``doc`` with ``rows``, writing changed fields."""
    # shortcut: an inline-table array (`tools = [{...}]`) is rewritten as [[tools]]
    # tables on save, losing its layout. Keep that form if users report writing it.
    old = list(doc.get(table, []))
    entries = tomlkit.aot()
    for origin, texts in rows:
        entry = tomlkit.table()
        if origin is not None and isinstance(old[origin], Table):
            entry = old[origin]
        elif origin is not None:
            entry.update(old[origin])
        for field in ENTRY_FIELDS[table]:
            text = texts[field.key].strip()
            if text != field_text(entry, field):
                _put_field(entry, field, text)
        if origin is None:
            entry.add(tomlkit.nl())
        entries.append(entry)
    if entries:
        doc[table] = entries
    else:
        doc.pop(table, None)


def describe_rows(table: str, before: list[Row], rows: list[Row]) -> list[str]:
    """Return lines naming ``table``'s entries and their changed fields, no value."""
    names = [texts["name"].strip() or "(no name)" for _, texts in rows]
    lines = [f"[[{table}]] = {', '.join(names) or 'none'}"]
    for name, (origin, texts) in zip(names, rows, strict=True):
        if origin is None:
            lines.append(f"{name}: added")
            continue
        changed = [
            key for key, text in texts.items() if text.strip() != before[origin][1][key]
        ]
        if changed:
            lines.append(f"{name}: {', '.join(changed)} changed")
    return lines


_FIELD_WORDS = {
    "frontmatter_overrides": "frontmatter_overrides",
    "source": "source",
    "path": "source",
    "name": "name",
}


def entry_problems(table: str, entries: object) -> list[str]:
    """Return the problems in a table list, naming each entry and field, no value."""
    if not isinstance(entries, list):
        return [f"[[{table}]] must be a list of tables"]
    baseline = set(config_errors({"tools": []}))
    problems: list[str] = []
    for number, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            problems.append(f"[[{table}]] entry {number} must be a table")
            continue
        alone = (
            {"tools": [entry]} if table == "tools" else {"tools": [], table: [entry]}
        )
        for error in config_errors(alone):
            if error in baseline:
                continue
            head = re.sub(r"^\[[^\]]*\] ", "", error).partition(": ")[0].lower()
            field = next((f for word, f in _FIELD_WORDS.items() if word in head), None)
            problem = f"[[{table}]] entry {number}" + (
                f": {field} is invalid" if field else " is invalid"
            )
            if problem not in problems:
                problems.append(problem)
    return problems


def problems_without_values(config: dict[str, Any]) -> list[str]:
    """Return the config's problems, naming each invalid field and rule, no values."""
    tools = config.get("tools", [])
    problems = [] if tools else config_errors({})
    problems += entry_problems("tools", tools) + entry_problems(
        "plugins", config.get("plugins", [])
    )
    entry_errors = set(config_errors(config))
    for problem in config_problems(config):
        if problem in entry_errors:
            continue
        rule, got, _ = problem.partition(", got ")
        if problem.startswith("["):
            problems.append(problem)
        elif got:
            problems.append(rule)
        else:
            problems.append(f"{problem.partition(' ')[0]} is invalid")
    return problems
