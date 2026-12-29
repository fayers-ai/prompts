"""The settings command: show and check the config file."""

from __future__ import annotations

from itertools import starmap
import subprocess
import sys
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from cline_hooks.quality.file_length import MAX_FILE_LINES

from .. import telemetry_core
from ..common.exit_reason import ExitReason
from ..guards.review_limit import DEFAULT_LIMIT
from ..guards.review_total import TOTAL_SETTINGS
from ..tools.setup import config_path, read_config, redact_credentials
from .projects import PROJECTS, project_entries, project_value
from .tables.contribute import CONTRIBUTE_SETTINGS
from .values.lists import as_list, parse_list, toml_value

if TYPE_CHECKING:
    from pathlib import Path

DEFAULT_JOBS = 4


def at_least_one(name: str, value: int) -> int:
    """Return ``value``, or raise ValueError naming ``name`` when it is not an int of at least 1."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be at least 1, got {value}")
    return value


Value = bool | int | float | str | tuple[str, ...]
"""A setting's default: a scalar, or a tuple for a setting that holds a list."""


class Setting(NamedTuple):
    """One config key, the value used when the file leaves it out, what it does, and whether installed prompts read it."""

    table: str
    key: str
    default: Value
    description: str
    rendered: bool = False
    per_project: bool = False


SETTINGS = (
    Setting(
        "update",
        "auto",
        True,
        "Run fai-prompts update in the background at session start.",
    ),
    Setting(
        "update",
        "channel",
        "latest",
        "Release to follow: latest (the newest) or lts (the rolling lts tag).",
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
        "In a session whose guards run, refuse contribute ready while no clean pr-review covers the PR head.",
    ),
    Setting(
        "contribute",
        "keep_up_to_date",
        False,
        "Make contribute sync rebase each open PR onto its base, even where the PR only lags the base. Off by default: sync rebases a PR only when it conflicts with its base.",
        per_project=True,
    ),
    *starmap(Setting, CONTRIBUTE_SETTINGS),
    *starmap(Setting, TOTAL_SETTINGS),
    Setting("benchmark", "jobs", DEFAULT_JOBS, "Benchmark cells to run in parallel."),
    Setting(
        "design",
        "adr_review",
        False,
        "Require an ADR, reviewed by a human, for each large design decision.",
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
        "work",
        "max_in_flight",
        3,
        "Asks a session works on at once. It queues the rest.",
        rendered=True,
        per_project=True,
    ),
    Setting(
        "work",
        "own_repos",
        (),
        "Patterns for the repos or projects where agents may file issues, PRs, code reviews and comments without asking, and where AFK may decide reversible choices alone. These repos also track work with GitHub issues: a fork or `work start` on an ask in one with no linked issue is refused, naming the `work link` fix. The work watcher flags a turn that works on an open memory task of such a repo's project with no issue or ticket, as `untracked_task`. A pattern is plain text with `*` globs, matched against the repo's remote string as written, in any remote form including a local path, such as `github.com/my-org/*` or `/srv/git/*`. Empty allows none.",
        rendered=True,
    ),
    Setting(
        "eta",
        "record_task_text",
        False,
        "Whether each finished fork's ETA actuals row keeps the first 2000 characters of its task text, for matching similar tasks. False records only the task length.",
        rendered=False,
    ),
    Setting(
        "work",
        "own_repos_guard",
        False,
        "Whether the shell guard blocks `gh` calls that file, change, close or merge an issue, PR, review or comment in a repo that no `own_repos` pattern matches. True turns the guard on. It does nothing while `own_repos` is empty.",
        rendered=False,
    ),
    Setting(
        "work",
        "comment_prefix",
        "",
        "Text the shell guard adds to the start of each comment or review body that a `gh` call writes in a repo matching `comment_prefix_repos`, such as `[bot] `. Include any space you want after it. A body with no way to rewrite it, from a file or stdin, is blocked until it starts with the prefix. Empty turns the check off.",
        rendered=False,
    ),
    Setting(
        "work",
        "comment_prefix_repos",
        (),
        "Patterns for the repos where `comment_prefix` applies, in the form of `own_repos` patterns. Empty turns the check off.",
        rendered=False,
    ),
    Setting(
        "work",
        "eyes_reaction",
        False,
        "Whether `watch gh-pr` adds an eyes reaction to each PR comment and review it reports, in a repo matching `comment_prefix_repos`, once per item. Off turns it off.",
        rendered=False,
    ),
    Setting(
        "scope",
        "managed",
        (),
        "Tool names, besides the ones this setup ships, that a core prompt may name. A write under src/llm_prompts/prompts/ that names an MCP server or npm package outside both is blocked.",
    ),
    Setting(
        "afk",
        "limit_factor",
        1.0,
        "Number to multiply the fork and review limits by while a pi session is AFK, rounded down to at least 1. Above 1 raises the limits and below 1 lowers them.",
        rendered=True,
    ),
    Setting(
        "session",
        "plugin_skills",
        True,
        "Add the skills of enabled Claude Code plugins to pi's skills setting. Turn it off when an extension adds them only where they apply.",
    ),
    Setting(
        "session",
        "code_mode",
        False,
        "Turn on Claude Code's experimental Code Mode on install. Turning it off later does not remove it.",
        rendered=True,
    ),
)

SECTIONS = {
    "General": ("update", "telemetry", "design"),
    "Reviews and work": (
        "reviews",
        "contribute",
        "work",
        "eta",
        "afk",
        "benchmark",
    ),
    "Code quality": ("quality",),
    "Agents": ("session", "scope"),
}
"""The settings editor's sections, each with the config tables whose settings it shows."""


DEPRECATED_ALIASES = {
    "session.plugin_skills": "pi.claude_plugin_skills",
    "session.code_mode": "claude.code_mode",
}
"""Each setting that moved, with the old ``table.key`` that ``configured`` still reads when the new key is unset."""


def configured(name: str, path: str | Path | None = None) -> bool | int | float | str:
    """Return a scalar setting's value for ``path`` from ``[projects]``, else from its table in the config file, else its default.

    Args:
        name: The setting as ``table.key``.
        path: The file or directory the value applies to. None reads only the global value.

    Raises:
        KeyError: When no setting has that name.
    """
    setting = {f"{s.table}.{s.key}": s for s in SETTINGS}[name]
    config = read_config()
    if path is not None:
        override = project_value(name, path, config)
        if override is not None:
            return override
    value = _config_value(config, setting.table, setting.key, _MISSING)
    if value is _MISSING and name in DEPRECATED_ALIASES:
        old_table, old_key = DEPRECATED_ALIASES[name].split(".")
        value = _config_value(config, old_table, old_key, _MISSING)
    if value is _MISSING:
        value = setting.default
    return cast("bool | int | float | str", value)


_MISSING = object()


def _config_value(
    config: dict[str, Any], table: str, key: str, default: object
) -> object:
    values = config.get(table)
    return values.get(key, default) if isinstance(values, dict) else default


def configured_list(name: str) -> list[str]:
    """Return a list setting's value from its table in the config file, else its default.

    Raises:
        KeyError: When no setting has that name.
    """
    return as_list(configured(name))


def parse_value(setting: Setting, text: str) -> int | float | str | list[str]:
    """Return ``text`` as the value ``setting`` takes: itself for a text setting, a list for a list setting, else a number.

    A list is a TOML array or names split by commas or spaces.

    Raises:
        ValueError: When the text is not that kind of value.
    """
    if isinstance(setting.default, tuple):
        return parse_list(f"{setting.table}.{setting.key}", text)
    if isinstance(setting.default, str):
        return text
    whole = type(setting.default) is int
    try:
        return int(text) if whole else float(text)
    except ValueError:
        kind = "whole number" if whole else "number"
        raise ValueError(f"{setting.table}.{setting.key} must be a {kind}") from None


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
            lines.append(f"{name} = {toml_value(table[setting.key])}")
        else:
            lines.append(f"{name} = {toml_value(setting.default)} (default)")
        if name == "reviews.max_in_flight" and isinstance(table.get("repos"), dict):
            lines.extend(
                f"reviews.repos.{scope} = {toml_value(limit)}"
                for scope, limit in table["repos"].items()
            )
    return [
        *lines,
        *(
            f'{PROJECTS}."{key}".{name} = {toml_value(value)}'
            for key, name, value in project_entries(config)
        ),
        "",
        f"Telemetry install id: {telemetry_core.install_id() or 'none'}",
    ]


COUNTS = ("benchmark.jobs", "work.max_in_flight")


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
            raise ExitReason("other", f"`fai-prompts {command}` failed.")
        print(f"Ran `fai-prompts {command}`.")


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
    from .checks.problems import config_problems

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
