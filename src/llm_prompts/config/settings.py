"""The settings command: show and check the config file."""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING, Any, NamedTuple

from cline_hooks.plugins.file_structure import MAX_FILE_LINES

from .. import telemetry_core
from ..common.exit_reason import ExitReason
from ..guards.review_limit import DEFAULT_LIMIT
from ..pi.context_settings import (
    PI_COUNTS,
    PI_SETTINGS,
    context_errors,
    tuning_errors,
)
from ..tools.repos import OWNER, REPO_NAMES
from ..tools.setup import (
    config_errors,
    config_path,
    read_config,
    redact_credentials,
)
from .projects import PROJECTS, project_entries, project_errors, project_value

if TYPE_CHECKING:
    from pathlib import Path

DEFAULT_JOBS = 4


def at_least_one(name: str, value: int) -> int:
    """Return ``value``, or raise ValueError naming ``name`` when it is not an int of at least 1."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be at least 1, got {value}")
    return value


class Setting(NamedTuple):
    """One scalar config key, the value used when the file leaves it out, what it does, and whether installed prompts read it."""

    table: str
    key: str
    default: bool | int | float | str
    description: str
    rendered: bool = False
    per_project: bool = False


SETTINGS = (
    Setting(
        "update",
        "auto",
        True,
        "Run llm-prompts update in the background at session start.",
    ),
    Setting("telemetry", "enabled", True, "Send anonymous usage events."),
    Setting(
        "reviews",
        "max_in_flight",
        DEFAULT_LIMIT,
        "Block gh pr create once you have this many open PRs in a repo.",
        per_project=True,
    ),
    Setting(
        "reviews",
        "require_local_review",
        True,
        "In pi, refuse contribute ready while no clean pr-review covers the PR head.",
    ),
    Setting("benchmark", "jobs", DEFAULT_JOBS, "Benchmark cells to run in parallel."),
    Setting(
        "output",
        "no_yap",
        False,
        "Turn on the no-yap skill in every session.",
        rendered=True,
    ),
    Setting(
        "quality",
        "enabled",
        False,
        "Check LLM-written code against the code rules in repos created after you turn this on, and in repos listed true under [quality.repos].",
        per_project=True,
    ),
    Setting(
        "quality",
        "agent_gate",
        False,
        "Block git push while the branch's changes have code-quality findings.",
        per_project=True,
    ),
    Setting(
        "quality",
        "max_file_lines",
        MAX_FILE_LINES,
        "Longest file the code-quality checks allow in changed code.",
        per_project=True,
    ),
    Setting(
        "quality",
        "max_function_size",
        50,
        "Largest function the code-quality checks allow where the repo sets no limit. Lines for JavaScript and TypeScript, statements for Python.",
        per_project=True,
    ),
    Setting(
        "quality",
        "max_complexity",
        10,
        "Highest cyclomatic complexity the code-quality checks allow where the repo sets no limit.",
        per_project=True,
    ),
    Setting(
        "quality",
        "max_test_ratio",
        3,
        "Most changed test lines the code-quality checks allow for each changed source line.",
        per_project=True,
    ),
    Setting(
        "quality",
        "min_test_ratio_lines",
        10,
        "Fewest source lines a change must add before the code-quality checks apply max_test_ratio.",
        per_project=True,
    ),
    Setting(
        "forks",
        "max_readers",
        10,
        "Forks of a role that does not write, such as a reader, that a pi session runs at once. It queues the rest. max_live caps writers and teams.",
        rendered=True,
    ),
    Setting(
        "work",
        "max_in_flight",
        3,
        "Asks a pi session works on at once. It queues the rest.",
        rendered=True,
        per_project=True,
    ),
    Setting(
        "work",
        "afk_max_in_flight",
        10,
        "Asks a pi session works on at once while it is AFK. It queues the rest.",
        rendered=True,
        per_project=True,
    ),
    Setting(
        "work",
        "issue_repos",
        " ".join(f"{OWNER}/{name}" for name in REPO_NAMES),
        "Space-separated `owner/repo` names whose work a GitHub issue tracks. A pi fork or `work start` on an ask in one of them with no linked issue gets a note naming the `work link` fix. Empty turns the note off.",
        rendered=True,
    ),
    Setting(
        "mcp",
        "full_schema_servers",
        "",
        "Space-separated MCP server names whose tools the pi codemode MCP tool list shows with every arg and its full nested type, uncapped. Each listed server makes the base context larger.",
        rendered=True,
    ),
    Setting(
        "afk",
        "limit_factor",
        1.0,
        "Number to multiply the fork and review limits by while a pi session is AFK, rounded down to at least 1. Above 1 raises the limits and below 1 lowers them.",
        rendered=True,
    ),
    *(
        Setting(table, key, default, text, rendered=True)
        for table, key, default, text in PI_SETTINGS
    ),
    Setting(
        "maintenance",
        "enabled",
        False,
        "Turn on maintenance mode for the lead session (every session, or only those under `maintenance.dir`): handle every PR watch, run retrospectives and look for improvements to the agent setup.",
        rendered=True,
    ),
    Setting(
        "maintenance",
        "dir",
        "",
        "Run maintenance mode only in sessions whose working directory is this folder or inside it. Empty runs it in every session.",
        rendered=True,
    ),
    Setting(
        "maintenance",
        "watcher",
        False,
        "In maintenance mode, send each pi lead user turn to `maintenance.watcher_model` in the background. Its findings (user frustration, ignored issues, setup problems) go into the next failure note for the lead.",
        rendered=True,
    ),
    Setting(
        "maintenance",
        "watcher_model",
        "",
        "The `<provider>/<id>` of the cheap model the maintenance watcher calls. Empty leaves the watcher off with a note. It never uses the main model.",
        rendered=True,
    ),
    Setting(
        "maintenance",
        "watcher_budget_usd",
        0.0,
        "Most the maintenance watcher spends per session, in US dollars. A call that could overrun it at the model's token rates is skipped. A model without rates is checked only after each call. 0 sets no cap.",
        rendered=True,
    ),
    Setting(
        "memory",
        "watcher",
        False,
        "Send each pi lead user turn to `memory.watcher_model` in the background, in or out of maintenance mode. The lasting user preferences and facts it finds go into the next note for the lead to write to memory.",
        rendered=True,
    ),
    Setting(
        "memory",
        "watcher_model",
        "",
        "The `<provider>/<id>` of the cheap model the memory watcher calls. Empty leaves the watcher off with a note. It never uses the main model. With `maintenance.watcher` on and the same model, one call serves both watchers and its cost splits evenly between their budgets.",
        rendered=True,
    ),
    Setting(
        "memory",
        "watcher_claude_model",
        "haiku",
        "The Claude Code model the memory watcher calls in the `fai` mods plugin, and the default `claude_model` of each `[[watchers]]` entry.",
        rendered=True,
    ),
    Setting(
        "memory",
        "watcher_budget_usd",
        0.0,
        "Most the memory watcher spends per session, in US dollars, checked like `maintenance.watcher_budget_usd`. 0 sets no cap.",
        rendered=True,
    ),
    Setting(
        "session",
        "compact_turns",
        300,
        "Turns a pi main session runs after its start or last compaction before a note tells it to compact and push more work to forks.",
        rendered=True,
    ),
    Setting(
        "session",
        "compact_minutes",
        120,
        "Minutes a pi main session runs after its start or last compaction before a note tells it to compact and push more work to forks.",
        rendered=True,
    ),
    Setting(
        "session",
        "compact_tokens",
        300000,
        "Context tokens a pi main session holds before a note tells it to compact and push more work to forks.",
        rendered=True,
    ),
    Setting(
        "pi",
        "claude_plugin_skills",
        True,
        "Add the skills of enabled Claude Code plugins to pi's skills setting. Turn it off when an extension adds them only where they apply.",
    ),
    Setting(
        "claude",
        "mods",
        True,
        "Install the fai mods plugin into Claude Code. Needs Claude Code 2.1.287 or newer.",
        rendered=True,
    ),
    Setting(
        "claude",
        "code_mode",
        False,
        "Turn on Claude Code's experimental Code Mode on install. Turning it off later does not remove it.",
        rendered=True,
    ),
)

SECTIONS = {
    "General": ("update", "telemetry", "output", "maintenance", "memory"),
    "Reviews and work": ("reviews", "forks", "work", "afk", "context", "benchmark"),
    "Code quality": ("quality",),
    "Agents": ("session", "pi", "claude", "mcp"),
    "Advanced": ("tuning",),
}
"""The settings editor's sections, each with the config tables whose settings it shows."""


def configured(name: str, path: str | Path | None = None) -> bool | int | float | str:
    """Return a setting's value for ``path`` from ``[projects]``, else from its table in the config file, else its default.

    Args:
        name: The setting as ``table.key``.
        path: The file or directory the value applies to. None reads only the global value.

    Raises:
        KeyError: When no setting has that name.
    """
    setting = {f"{s.table}.{s.key}": s for s in SETTINGS}[name]
    config = read_config()
    if path is not None:
        value = project_value(name, path, config)
        if value is not None:
            return value
    table = config.get(setting.table)
    return (
        table.get(setting.key, setting.default)
        if isinstance(table, dict)
        else setting.default
    )


def parse_value(setting: Setting, text: str) -> int | float | str:
    """Return ``text`` as the value ``setting`` takes: itself for a text setting, else a number.

    Raises:
        ValueError: When the text is not that kind of number.
    """
    if isinstance(setting.default, str):
        return text
    whole = type(setting.default) is int
    try:
        return int(text) if whole else float(text)
    except ValueError:
        kind = "whole number" if whole else "number"
        raise ValueError(f"{setting.table}.{setting.key} must be a {kind}") from None


def _toml_value(value: Any) -> str:
    return str(value).lower() if isinstance(value, bool) else str(value)


def _entries(title: str, entries: Any) -> list[str]:
    if not isinstance(entries, list) or not entries:
        return [f"{title}: none"]
    return [f"{title}:"] + [
        redact_credentials(
            f"  {entry.get('name')}  {entry.get('source')}"
            if isinstance(entry, dict)
            else f"  {entry!r}"
        )
        for entry in entries
    ]


def report(config: dict[str, Any]) -> list[str]:
    """Return the lines that show a parsed config's tools, plugins and settings, and the telemetry install id."""
    lines = [
        f"Config: {config_path()}",
        "",
        *_entries("Tools", config.get("tools")),
        *_entries("Plugins", config.get("plugins")),
        "",
    ]
    for setting in SETTINGS:
        table = config.get(setting.table)
        table = table if isinstance(table, dict) else {}
        name = f"{setting.table}.{setting.key}"
        if setting.key in table:
            lines.append(f"{name} = {_toml_value(table[setting.key])}")
        else:
            lines.append(f"{name} = {_toml_value(setting.default)} (default)")
        if name == "reviews.max_in_flight" and isinstance(table.get("repos"), dict):
            lines.extend(
                f"reviews.repos.{scope} = {_toml_value(limit)}"
                for scope, limit in table["repos"].items()
            )
    return [
        *lines,
        *(
            f'{PROJECTS}."{key}".{name} = {_toml_value(value)}'
            for key, name, value in project_entries(config)
        ),
        "",
        f"Telemetry install id: {telemetry_core.install_id() or 'none'}",
    ]


COUNTS = (
    "benchmark.jobs",
    "forks.max_readers",
    "work.max_in_flight",
    "work.afk_max_in_flight",
    "session.compact_turns",
    "session.compact_minutes",
    "session.compact_tokens",
    *PI_COUNTS,
)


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
    from ..pi.fork_limits import watcher_errors

    return (
        config_errors(config)
        + _count_errors(config)
        + _afk_factor_errors(config)
        + context_errors(config)
        + tuning_errors(config)
        + project_errors(config)
        + watcher_errors(config)
    )


def _has_terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _apply(changed_tables: set[str]) -> None:
    """Run ``setup`` for changed tools, then ``update`` for changed tools or plugins.

    Raises:
        ExitReason: ``other`` when a command fails.
    """
    commands = ["setup"] if "tools" in changed_tables else []
    if changed_tables:
        commands.append("update")
    for command in commands:
        if subprocess.run([sys.argv[0], command], check=False).returncode:
            raise ExitReason("other", f"`llm-prompts {command}` failed.")
        print(f"Ran `llm-prompts {command}`.")


def run(*, check: bool) -> None:
    """Open the settings editor in a terminal, or print the config and what it governs.

    The print shows each tool's settings, the files the tools left at their old paths
    and the config's errors.

    Args:
        check: Print the config even in a terminal.

    Raises:
        ExitReason: ``config_invalid`` when the config has errors or is not
            valid TOML.
    """
    from ..home import leftovers_report
    from . import tool_settings

    if not check and _has_terminal():
        from .edit import load_doc
        from .settings_app import SettingsApp

        app = SettingsApp(load_doc(), tool_settings.load_tools())
        if app.run():
            _apply(app.changed_tables)
        return
    try:
        config = read_config()
    except ExitReason:
        print(leftovers_report())
        raise
    print("\n".join(report(config) + tool_settings.report(tool_settings.load_tools())))
    print(f"\n{leftovers_report()}")
    errors = config_problems(config)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        raise ExitReason("config_invalid")
