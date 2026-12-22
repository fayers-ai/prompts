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
from ..pi.afk_settings import AFK_COUNTS, AFK_SETTINGS
from ..pi.context_settings import PI_COUNTS, PI_SETTINGS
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


Value = bool | int | float | str | tuple[str, ...] | tuple[int, ...]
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
        "output",
        "no_yap",
        False,
        "Turn on the no-yap skill in every session.",
        rendered=True,
    ),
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
        "forks",
        "max_live",
        10,
        "Writer and team forks, counting the forks of its teams, that a pi session runs at once. It queues the rest. max_readers caps the other roles.",
        rendered=True,
    ),
    Setting(
        "forks",
        "max_readers",
        10,
        "Forks of a role that does not write, such as a reader, that a pi session runs at once. It queues the rest. max_live caps writers and teams.",
        rendered=True,
    ),
    Setting(
        "forks",
        "require_tier",
        True,
        "Refuse a pi writer or team fork that names no agent, model or from, as it would run at the lead's own model, and a writer or team fork on a judgment tier (a reasoner or reviewer agent, or an opus model) that gives no reason. The refusal names the tiers: worker@haiku, worker@sonnet and reasoner@opus.",
    ),
    Setting(
        "forks",
        "own_base",
        "pushed",
        "Where a pi fork writer that gets a branch but no base starts: pushed (the push remote's tip of the current branch, else of the default branch) or local (the local current branch).",
    ),
    Setting(
        "forks",
        "workspace_marker",
        "",
        "File name at the root of a multi-package workspace, where each package is its own git checkout. A pi writer fork that targets such a root gets a worktree made by workspace_create. Empty turns it off.",
    ),
    Setting(
        "forks",
        "workspace_create",
        "",
        "Shell command that makes a worktree of the workspace for a pi writer fork. It runs in the workspace root. {root} is the root, {path} the new worktree path (<root>/worktrees/fork-<name>) and {name} the fork name.",
    ),
    Setting(
        "forks",
        "workspace_remove",
        "",
        "Shell command that removes that worktree, with {root} and {path}. Empty leaves the worktree in place.",
    ),
    Setting(
        "asks",
        "max_pending",
        10,
        "Most pinned asks that wait on the user at once in a pi session. The asks tool refuses more.",
        rendered=True,
    ),
    Setting(
        "work",
        "pin_user_approval",
        True,
        "Whether the note for a PR that waits on the user's approval tells the lead to pin an ask for it.",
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
        "max_discovered",
        5,
        "Most queued asks that pi's issue discovery adds at once for open issues of the own repos, best Priority score first. 0 turns discovery of issues off.",
        rendered=True,
    ),
    Setting(
        "work",
        "own_repos",
        (),
        "Patterns for the repos or projects where agents may file issues, PRs, code reviews and comments without asking, and where AFK may decide reversible choices alone. These repos also track work with GitHub issues: a fork or `work start` on an ask in one with no linked issue is refused, naming the `work link` fix. The work watcher flags a turn that works on an open memory task of such a repo's project with no issue or ticket, as `untracked_task`. A pattern is plain text with `*` globs, matched against the repo's remote string as written, in any remote form including a local path, such as `github.com/my-org/*` or `/srv/git/*`. Empty allows none.",
        rendered=True,
    ),
    Setting(
        "work",
        "issue_sources",
        (),
        "The `owner/repo` names of the issue sources a lead session follows. The lead starts one `fai-prompts watch gh-issue --follow` and one `fai-prompts watch gh-triage --follow --others-only` for them at session start. It acts on each issue that changes and on each new PR by another author. Empty follows none.",
        rendered=True,
    ),
    Setting(
        "eta",
        "branch_types",
        (
            "fix=fix",
            "bugfix=fix",
            "feat=feature",
            "feature=feature",
            "refactor=refactor",
            "docs=docs",
            "test=test",
            "chore=chore",
        ),
        "`prefix=type` pairs that give a fork on a branch its task type for the ETA. A branch segment that is a prefix, or starts with it and a dash, such as `x/fix-foo`, gives the type. Empty turns branch types off.",
        rendered=False,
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
        "mcp",
        "full_schema_servers",
        (),
        "MCP server names whose tools the pi codemode MCP tool list shows with every arg and its full nested type, uncapped. Each listed server makes the base context larger.",
        rendered=True,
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
    *(
        Setting(table, key, default, text, rendered=True)
        for table, key, default, text in (*AFK_SETTINGS, *PI_SETTINGS)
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
        "watcher",
        "maintenance",
        False,
        "In maintenance mode, send each pi lead user turn to `watcher.maintenance_model` in the background. Its findings (ignored issues, setup problems) go into the next failure note for the lead.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "maintenance_model",
        "",
        "The `<provider>/<id>` of the cheap model the maintenance watcher calls. Empty leaves the watcher off with a note. It never uses the main model.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "maintenance_budget_usd",
        0.0,
        "Most the maintenance watcher spends per session, in US dollars. A call that could overrun it at the model's token rates is skipped. A model without rates is checked only after each call. 0 sets no cap.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "frustration",
        False,
        "Send each pi lead user turn to `watcher.frustration_model` in the background, in or out of maintenance mode. It flags a user who is annoyed or repeats a correction, and tells the lead to stop and re-read the user's ask.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "frustration_model",
        "",
        "The `<provider>/<id>` of the cheap model the frustration watcher calls. Empty leaves the watcher off with a note. It never uses the main model.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "frustration_budget_usd",
        0.0,
        "Most the frustration watcher spends per session, in US dollars, checked like `watcher.maintenance_budget_usd`. 0 sets no cap.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "memory",
        False,
        "Send each pi lead user turn to `watcher.memory_model` in the background, in or out of maintenance mode. The lasting user preferences and facts and the new work it finds go into the next note. The lead writes them to memory, unless `watcher.distill` is on and the distill watcher writes them.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "memory_model",
        "",
        "The `<provider>/<id>` of the cheap model the memory watcher calls. Empty leaves the watcher off with a note. It never uses the main model. With `watcher.maintenance` on and the same model, one call serves both watchers and its cost splits evenly between their budgets.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "claude_model",
        "haiku",
        "The Claude Code model the memory watcher calls in the `fai` mods plugin, and the default `claude_model` of each `[[watcher.custom]]` entry.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "memory_budget_usd",
        0.0,
        "Most the memory watcher spends per session, in US dollars, checked like `watcher.maintenance_budget_usd`. 0 sets no cap.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "distill",
        False,
        "Run the distill watcher on `watcher.memory_model` in pi after each turn the memory watcher flags: it searches memory, adds each new fact it finds as an observation, and creates a `task/` entity for each new piece of work the user asked for.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "distill_budget_usd",
        0.0,
        "Most the distill watcher spends per session, in US dollars. 0 sets no cap.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "work",
        False,
        "Run the work watcher in pi and the Claude Code `fai` mod after each turn: it flags work with no work ask, or that overlaps an existing ask, open issue, live fork or memory task.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "work_model",
        "",
        "The `<provider>/<id>` model the work watcher runs on, such as `anthropic/claude-haiku-4-5`. Empty leaves the work watcher off.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "work_budget_usd",
        0.0,
        "Most the work watcher spends per session, in US dollars. 0 sets no cap.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "work_dry_run",
        False,
        "Make the work watcher only log each action it would take as `would: ...`, in `/watcher` and its session state, and not send a note to the agent.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "agreeability",
        False,
        "Run the agreeability watcher, which flags a run of plain approvals of the agent's proposals, outside AFK.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "agreeability_model",
        "",
        "The `<provider>/<id>` of the cheap model the agreeability watcher calls. Empty leaves the watcher off with a note. It never uses the main model.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "agreeability_budget_usd",
        0.0,
        "Most the agreeability watcher spends per session, in US dollars. 0 sets no cap.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "yappiness",
        False,
        "Run the yappiness watcher, which flags a reply with parts the user did not ask for and need not act on.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "yappiness_model",
        "",
        "The `<provider>/<id>` of the cheap model the yappiness watcher calls. Empty leaves the watcher off with a note. It never uses the main model.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "yappiness_budget_usd",
        0.0,
        "Most the yappiness watcher spends per session, in US dollars. 0 sets no cap.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "yappiness_block",
        False,
        "Make the yappiness watcher hold a flagged reply until the lead rewrites it shorter in the same turn. It adds the watcher call's wait to each turn.",
        rendered=True,
    ),
    Setting(
        "session",
        "compact_turns",
        300,
        "Turns a main session runs after its start or last compaction before a note tells it to compact and push more work to forks.",
        rendered=True,
    ),
    Setting(
        "session",
        "compact_minutes",
        120,
        "Minutes a main session runs after its start or last compaction before a note tells it to compact and push more work to forks.",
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
        "session",
        "cache_compact_tokens",
        150000,
        "Context tokens a pi main session holds before it compacts itself at idle, just before its prompt cache expires. 0 turns it off.",
        rendered=True,
    ),
    Setting(
        "session",
        "cache_compact_minutes",
        0,
        "Minutes a pi main session waits idle, up to 30, before it compacts itself, kept warm by cache refreshes. 0 compacts just before the cache expires.",
        rendered=True,
    ),
    Setting(
        "watcher",
        "extensions",
        (),
        "Extension paths a tool watcher's `pi -p` child loads, such as the provider extension of its model.",
    ),
    Setting(
        "session",
        "plugin_skills",
        True,
        "Add the skills of enabled Claude Code plugins to pi's skills setting. Turn it off when an extension adds them only where they apply.",
    ),
    Setting(
        "output",
        "collapse_turns",
        False,
        "Show the tool rows of each finished agent turn as one summary line until Ctrl+O or a click expands them.",
    ),
    Setting(
        "mods",
        "enabled",
        True,
        "Install the fai mods plugin into Claude Code. Needs Claude Code 2.1.287 or newer.",
        rendered=True,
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
    "General": ("update", "telemetry", "output", "design", "maintenance"),
    "Watchers": ("watcher",),
    "Memory": ("memory",),
    "Reviews and work": (
        "reviews",
        "contribute",
        "forks",
        "work",
        "asks",
        "eta",
        "afk",
        "context",
        "benchmark",
    ),
    "Code quality": ("quality",),
    "Agents": ("session", "mods", "mcp", "scope"),
    "Advanced": ("tuning",),
}
"""The settings editor's sections, each with the config tables whose settings it shows."""


DEPRECATED_ALIASES = {
    "watcher.memory": "memory.watcher",
    "watcher.memory_model": "memory.watcher_model",
    "watcher.memory_budget_usd": "memory.watcher_budget_usd",
    "watcher.distill": "memory.distill",
    "watcher.distill_budget_usd": "memory.distill_budget_usd",
    "session.plugin_skills": "pi.claude_plugin_skills",
    "output.collapse_turns": "pi.collapse_turns",
    "mods.enabled": "claude.mods",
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


def parse_value(
    setting: Setting, text: str
) -> int | float | str | list[str] | list[int]:
    """Return ``text`` as the value ``setting`` takes: itself for a text setting, a list for a list setting, else a number.

    A list is a TOML array or names split by commas or spaces.

    Raises:
        ValueError: When the text is not that kind of value.
    """
    if isinstance(setting.default, tuple):
        return parse_list(f"{setting.table}.{setting.key}", text, setting.default)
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


COUNTS = (
    "benchmark.jobs",
    "forks.max_live",
    "forks.max_readers",
    "work.max_in_flight",
    "work.max_discovered",
    "asks.max_pending",
    "session.compact_turns",
    "session.compact_minutes",
    "session.compact_tokens",
    "session.cache_compact_tokens",
    "session.cache_compact_minutes",
    *AFK_COUNTS,
    *PI_COUNTS,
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
