"""Command line parsers for llm-prompts."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from llm_prompts.benchmark.cli.arguments import add_arguments as add_benchmark_arguments
from llm_prompts.common.cli.parser import SubcommandErrorParser
from llm_prompts.config.cmd.settings import add_settings_commands
from llm_prompts.install import REMOVED_AGENTS

from .constants import _AGENTS


def _add_alias(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    name: str,
    parents: list[argparse.ArgumentParser],
    **defaults: Any,
) -> None:
    """Add ``name`` as a hidden old name that parses as the command ``defaults`` name."""
    (alias := subparsers.add_parser(name, parents=parents)).set_defaults(
        usage_parser=alias, **defaults
    )


def _list_public(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """Show only the subcommands that have help text in usage and help."""
    subparsers.metavar = (
        "{" + ",".join(action.dest for action in subparsers._choices_actions) + "}"
    )


def _add_core_parsers(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """Add the install, source, setup, settings, update, and uninstall commands."""
    install_parser = subparsers.add_parser(
        "install",
        help="Set up a new agent's rules, workflows, and skills. Use `update` to apply changes.",
    )
    install_parser.add_argument(
        "agent",
        choices=[*_AGENTS, "all"],
        help="Agent to install for, or 'all'.",
    )
    install_parser.add_argument(
        "-v", "--verbose", action="store_true", help="Show debug output."
    )
    install_parser.add_argument(
        "--no-update",
        action="store_true",
        help="Skip running setup before installing.",
    )
    install_parser.add_argument(
        "--agent-config",
        metavar="PATH",
        help="Kiro agent JSON to patch with resource entries.",
    )
    install_parser.add_argument(
        "--root",
        type=Path,
        metavar="DIR",
        help="Install root used as the home directory.",
    )
    source_parser = subparsers.add_parser(
        "source", help="Show source file locations for an agent."
    )
    source_parser.add_argument(
        "agent",
        choices=_AGENTS,
        help="Agent to show sources for.",
    )
    setup_parser = subparsers.add_parser(
        "setup", help="Install all configured tools with their overlay packages."
    )
    setup_parser.add_argument(
        "--init", action="store_true", help="Create a starter config file."
    )
    setup_parser.add_argument(
        "-n",
        "--dry-run",
        action="store_true",
        help="Show commands without running them.",
    )
    setup_parser.add_argument(
        "tool", nargs="?", help="Install only this tool (by name from config)."
    )
    settings_parser = subparsers.add_parser(
        "settings",
        help="Print the config file's tools, plugins and settings, its errors and the files the tools left at their old paths.",
    )
    add_settings_commands(settings_parser)
    update_parser = subparsers.add_parser(
        "update",
        help="Check for and list updates, then update all installed agents and restart services.",
    )
    update_parser.add_argument(
        "--check",
        action="store_true",
        help="Report available updates without applying them.",
    )
    update_parser.add_argument(
        "-v", "--verbose", action="store_true", help="Show every file changed."
    )
    update_parser.add_argument("--auto", action="store_true", help=argparse.SUPPRESS)
    update_parser.add_argument(
        "--hold", action="append", default=[], metavar="NAME", help=argparse.SUPPRESS
    )
    update_parser.add_argument(
        "--only",
        type=Path,
        action="append",
        default=[],
        metavar="PATH",
        help="Reinstall only the prompt or pi extension built from this edited file. "
        "Repeatable. Any file that cannot be reinstalled alone runs a full update.",
    )
    uninstall_parser = subparsers.add_parser(
        "uninstall",
        help="Remove installed rules, workflows, skills, and agent config patches.",
    )
    uninstall_parser.add_argument(
        "agent",
        choices=[*_AGENTS, *REMOVED_AGENTS, "all"],
        help="Agent to uninstall, or 'all'.",
    )
    uninstall_parser.add_argument(
        "-v", "--verbose", action="store_true", help="Show debug output."
    )
    _add_alias(subparsers, "doctor", [], command="settings", check=True)


def _add_dev_parser(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """Add the ``dev`` command and the old names of its subcommands."""
    dev_parser = subparsers.add_parser(
        "dev", help="Commands for developing fai-prompts itself."
    )
    dev_sub = dev_parser.add_subparsers(dest="dev_command", required=True)
    size_report_args = argparse.ArgumentParser(add_help=False)
    size_report_args.add_argument(
        "--base-root",
        type=Path,
        required=True,
        help="Base revision's prompts directory to compare against.",
    )
    benchmark_args = argparse.ArgumentParser(add_help=False)
    add_benchmark_arguments(benchmark_args)
    for name, dev_help, dev_args in (
        (
            "check",
            "Check prompt sizes against size/limits.py's thresholds and pi extensions for default factories and summary headers.",
            [],
        ),
        (
            "size-report",
            "Print a markdown report of prompt size changes against a base.",
            [size_report_args],
        ),
        (
            "benchmark",
            "Run agents through scenarios on two fai-prompts refs and compare the results.",
            [benchmark_args],
        ),
    ):
        (
            dev_command := dev_sub.add_parser(name, help=dev_help, parents=dev_args)
        ).set_defaults(usage_parser=dev_command)
        _add_alias(subparsers, name, dev_args, command="dev", dev_command=name)


def build_parser(
    version_parser: argparse.ArgumentParser,
) -> argparse.ArgumentParser:
    """Return the parser."""
    parser: argparse.ArgumentParser = SubcommandErrorParser(
        prog="fai-prompts",
        description="Manage LLM prompt rules, workflows, and skills.",
        parents=[version_parser],
    )
    subparsers = parser.add_subparsers(dest="command")
    _add_core_parsers(subparsers)
    _add_dev_parser(subparsers)
    _list_public(subparsers)
    return parser
