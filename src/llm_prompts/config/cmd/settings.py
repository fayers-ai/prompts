"""The ``llm-prompts settings get`` and ``settings set`` commands."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

import tomlkit

from llm_prompts import telemetry_core
from llm_prompts.common.exit_reason import ExitReason
from llm_prompts.config.edit import load_doc, save_doc
from llm_prompts.config.settings import SETTINGS, Setting, configured, parse_value, run
from llm_prompts.config.values.lists import toml_value

if TYPE_CHECKING:
    import argparse


def _find(name: str) -> Setting:
    for setting in SETTINGS:
        if f"{setting.table}.{setting.key}" == name:
            return setting
    raise ExitReason("other", f"Unknown setting {name!r}. Use table.key.")


def get(name: str) -> str:
    """Return a setting's configured value, else its default.

    Returns:
        The value as the config file shows it.

    Raises:
        ExitReason: ``other`` when no setting has that name.
    """
    _find(name)
    return toml_value(configured(name))


def _parse(setting: Setting, text: str) -> object:
    name = f"{setting.table}.{setting.key}"
    if isinstance(setting.default, bool):
        if text.lower() not in {"true", "false"}:
            raise ValueError(f"{name} must be true or false")
        return text.lower() == "true"
    return parse_value(setting, text)


def set_value(assignment: str) -> str:
    """Write ``table.key=value`` to the config file, keeping its other content.

    Returns:
        The line written, as ``table.key = value``.

    Raises:
        ExitReason: ``other`` when the assignment is not a known
            setting with a value of its type.
    """
    name, separator, text = assignment.partition("=")
    if not separator:
        raise ExitReason("other", "Use table.key=value.")
    setting = _find(name)
    try:
        value = _parse(setting, text)
    except ValueError as error:
        raise ExitReason("other", str(error)) from None
    loaded = load_doc()
    table = loaded.doc.setdefault(setting.table, tomlkit.table())
    if not isinstance(table, dict):
        raise ExitReason("config_invalid", f"[{setting.table}] must be a table.")
    table[setting.key] = value
    save_doc(loaded)
    return f"{name} = {toml_value(value)}"


def add_settings_commands(parser: argparse.ArgumentParser) -> None:
    """Add ``--check``, ``--id``, ``get`` and ``set`` to the ``settings`` parser."""
    parser.add_argument(
        "--check",
        action="store_true",
        help="Print the config even in a terminal instead of opening the editor.",
    )
    parser.add_argument(
        "--id",
        action="store_true",
        help="Print only the telemetry install id, else nothing and exit 1.",
    )
    commands = parser.add_subparsers(dest="settings_command")
    commands.add_parser(
        "get", help="Print one setting's value, else its default."
    ).add_argument("name", metavar="TABLE.KEY")
    commands.add_parser("set", help="Set one setting in the config file.").add_argument(
        "assignment", metavar="TABLE.KEY=VALUE"
    )


def run_settings_command(args: argparse.Namespace) -> None:
    """Run ``settings``: ``get``, ``set``, ``--id``, else the editor.

    Raises:
        ExitReason: ``other`` when ``--id`` finds no install id.
    """
    command = getattr(args, "settings_command", None)
    if command == "get":
        sys.stdout.write(get(args.name) + "\n")
    elif command == "set":
        sys.stdout.write(set_value(args.assignment) + "\n")
    elif getattr(args, "id", False):
        install_id = telemetry_core.install_id()
        if not install_id:
            raise ExitReason("other")
        sys.stdout.write(install_id + "\n")
    else:
        run(check=args.check)
