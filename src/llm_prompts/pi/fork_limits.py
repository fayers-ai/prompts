"""The pi-context ``forks.json`` content built from ``config.toml``."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..common.console import log
from ..common.exit_reason import ExitReason
from ..config.migrate.afk_ask_limit import migrate_afk_max_in_flight
from ..config.migrate_own_repos import migrate_own_repos
from ..size.limits import BYTES_PER_TOKEN
from ..tools.repos import OWNER, REPO_NAMES
from ..tools.setup import read_config
from .afk import afk_factor
from .context_settings import pace_minutes
from .watchers.extensions import watcher_extensions
from .watchers.migrate import migrate_watcher_settings
from .watchers.overlay import custom_entries, with_overlay_watchers

PROJECT_KEYS = {
    "work.max_in_flight": "maxWork",
    "quality.max_file_lines": "maxFileLines",
}
"""The per-project settings pi-context reads, by their ``forks.json`` key."""

CHECKPOINT_KEYS = {
    "ceilingTokens": "ceiling_tokens",
    "nudgeTokens": "nudge_tokens",
    "paceMinutes": "pace_minutes",
    "shape": "fold_shape",
}
"""The ``[context]`` key of each pi ``settings.json`` ``llmPrompts.checkpoint`` value."""


def memory_watcher() -> dict[str, Any]:
    """Return the memory watcher's ``forks.json`` keys.

    An explicit ``watcher.memory_budget_usd = 0`` stays uncapped.
    """
    from ..config.settings import configured

    return {
        "memoryWatcher": configured("watcher.memory") or None,
        "memoryWatcherModel": configured("watcher.memory_model") or None,
        "memoryWatcherBudgetUsd": configured("watcher.memory_budget_usd") or None,
    }


CLAUDE_WORK_FLAGS = {
    "overlap_issue": "link the issue",
    "overlap_fork": "reuse the fork",
    "overlap_task": "resume the memory task",
}
"""The work watcher flags the fai mod keeps, each with the action a Claude Code agent takes, as it has no work asks."""


def work_watcher(model: str | None = None) -> dict[str, Any]:
    """Return the work watcher's ``forks.json`` keys, with ``model`` in place of ``watcher.work_model`` where given."""
    from ..config.settings import configured

    return {
        "workWatcher": configured("watcher.work") or None,
        "workWatcherModel": model or configured("watcher.work_model") or None,
        "workWatcherBudgetUsd": configured("watcher.work_budget_usd") or None,
        "workWatcherDryRun": True if configured("watcher.work_dry_run") else None,
    }


def agreeability_watcher(model: str | None = None) -> dict[str, Any]:
    """Return the agreeability watcher's ``forks.json`` keys, with ``model`` in place of ``watcher.agreeability_model`` where given."""
    from ..config.settings import configured

    return {
        "agreeabilityWatcher": configured("watcher.agreeability") or None,
        "agreeabilityWatcherModel": model
        or configured("watcher.agreeability_model")
        or None,
        "agreeabilityWatcherBudgetUsd": configured("watcher.agreeability_budget_usd")
        or None,
    }


def yappiness_watcher(model: str | None = None) -> dict[str, Any]:
    """Return the yappiness watcher's ``forks.json`` keys, with ``model`` in place of ``watcher.yappiness_model`` where given."""
    from ..config.settings import configured

    return {
        "yappinessWatcher": configured("watcher.yappiness") or None,
        "yappinessWatcherModel": model or configured("watcher.yappiness_model") or None,
        "yappinessWatcherBudgetUsd": configured("watcher.yappiness_budget_usd") or None,
        "yappinessWatcherBlock": configured("watcher.yappiness_block") or None,
    }


WATCHER_SCOPES = ("lead", "maintenance")
"""Where a ``[[watcher.custom]]`` entry runs: every lead session, or maintenance mode only."""

WATCHER_TRIGGERS = ("turn", "user_message")
"""When a ``[[watcher.custom]]`` entry runs: at the end of each turn, or on each user message."""


FINDINGS_ERROR = (
    "needs one [[watcher.custom.findings]] table per finding, each with a name and"
    " a look_for text, or a [watcher.custom.flags] table of finding names to what each"
    " looks for"
)
"""The problem with a ``[[watcher.custom]]`` entry that lists no valid findings."""


def watcher_flags(entry: dict[str, Any]) -> dict[str, str] | None:
    """Return a ``[[watcher.custom]]`` entry's finding names mapped to what each looks for, or None when malformed.

    The entry lists them as ``[[watcher.custom.findings]]`` tables, or as a ``[watcher.custom.flags]`` table.
    """
    findings = entry.get("findings")
    if findings is None:
        flags = entry.get("flags")
    elif "flags" in entry or not (
        isinstance(findings, list)
        and all(
            isinstance(each, dict)
            and isinstance(each.get("name"), str)
            and isinstance(each.get("look_for"), str)
            for each in findings
        )
    ):
        return None
    else:
        flags = {each["name"]: each["look_for"] for each in findings}
    if not (
        isinstance(flags, dict)
        and flags
        and all(isinstance(text, str) for text in flags.values())
    ):
        return None
    return flags


def watcher_errors(config: dict[str, Any]) -> list[str]:
    """Return the problems with each ``[[watcher.custom]]`` entry of a parsed config."""
    entries = custom_entries(config)
    if not isinstance(entries, list):
        return ["[[watcher.custom]] must be a list of tables"]
    errors = []
    names = {
        "maintenance",
        "memory",
        "distill",
        "work",
        "agreeability",
        "yappiness",
        "frustration",
    }
    tooled = {"distill"}
    for index, entry in enumerate(entries):
        where = f"[[watcher.custom]] entry {index + 1}"
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            errors.append(f"{where} needs a name")
            continue
        if entry["name"] in names:
            errors.append(f"{where} name {entry['name']} is already taken")
        names.add(entry["name"])
        if watcher_flags(entry) is None:
            errors.append(f"{where} {FINDINGS_ERROR}")
        if entry.get("scope", "lead") not in WATCHER_SCOPES:
            errors.append(f"{where} scope must be one of {', '.join(WATCHER_SCOPES)}")
        if entry.get("trigger", "turn") not in WATCHER_TRIGGERS:
            errors.append(
                f"{where} trigger must be one of {', '.join(WATCHER_TRIGGERS)}"
            )
        errors += _tool_errors(entry, names - {entry["name"]}, tooled, where)
        entry_type = entry.get("session_entry")
        if "session_entry" in entry and not (
            isinstance(entry_type, str) and entry_type
        ):
            errors.append(f"{where} session_entry must be a non-empty string")
        context = entry.get("context", [])
        if not (isinstance(context, list) and all(isinstance(n, str) for n in context)):
            errors.append(f"{where} context must be a list of source names")
        errors += _before_errors(entry, where)
        errors += [
            f"{where} {key} must be true or false"
            for key in ("isolate", "dry_run")
            if not isinstance(entry.get(key, False), bool)
        ]
    return errors


def _before_errors(entry: dict[str, Any], where: str) -> list[str]:
    """Return the problems with a ``[[watcher.custom]]`` entry's ``before`` tool names."""
    before = entry.get("before", [])
    if not (isinstance(before, list) and all(isinstance(t, str) and t for t in before)):
        return [f"{where} before must be a list of tool names"]
    if before and entry.get("tools"):
        return [f"{where} before does not apply to a tool watcher"]
    return []


def _tool_errors(
    entry: dict[str, Any], earlier: set[str], tooled: set[str], where: str
) -> list[str]:
    """Return the problems with a ``[[watcher.custom]]`` entry's tool watcher keys.

    ``tooled`` names the built-in and earlier tool watchers, and gains this entry
    when it has tools.
    """
    errors = []
    tools = entry.get("tools", [])
    if tools:
        tooled.add(entry["name"])
    if not (
        isinstance(tools, list)
        and all(isinstance(tool, str) and tool.startswith("mcp__") for tool in tools)
    ):
        errors.append(f"{where} tools must be a list of MCP tool names")
    after = entry.get("after")
    if "after" not in entry:
        if tools:
            errors.append(f"{where} after must name the watcher it runs after")
    elif not isinstance(after, str):
        errors.append(f"{where} after must be a string")
    elif not tools:
        errors.append(f"{where} after needs tools")
    elif after not in earlier:
        errors.append(f"{where} after must name a built-in or earlier watcher")
    elif after in tooled:
        errors.append(f"{where} after must not name a tool watcher")
    checks = {
        "task must be a string": "task" in entry and not isinstance(entry["task"], str),
        "isolate does not apply to a tool watcher": bool(tools)
        and entry.get("isolate") is True,
    }
    return errors + [f"{where} {text}" for text, failed in checks.items() if failed]


def custom_watchers(config: dict[str, Any]) -> list[dict[str, Any]] | None:
    """Return each ``[[watcher.custom]]`` entry as pi-context reads it, or None with none."""
    if watcher_errors(config):
        return None
    return [
        {
            "name": entry["name"],
            "label": entry.get("label", f"{entry['name']} watcher"),
            "flags": watcher_flags(entry),
            "model": entry.get("model", ""),
            "budgetUsd": entry.get("budget_usd", 0),
            "scope": entry.get("scope", "lead"),
            "trigger": entry.get("trigger", "turn"),
            "enabled": entry.get("enabled", True),
            "sessionEntry": entry.get("session_entry", ""),
            "context": entry.get("context", []),
            "isolate": entry.get("isolate", False),
            **(
                {"claude_model": entry["claude_model"]}
                if "claude_model" in entry
                else {}
            ),
            **{
                key: entry[key]
                for key in ("tools", "after", "task")
                if key in entry and entry.get("tools")
            },
            **({"dryRun": True} if entry.get("dry_run") else {}),
            **({"before": entry["before"]} if entry.get("before") else {}),
        }
        for entry in custom_entries(config)
    ] or None


def _maintenance_dir() -> str | None:
    """Return the resolved ``maintenance.dir``, or None where it is unset."""
    from ..config.settings import configured

    dir_ = configured("maintenance.dir")
    return str(Path(str(dir_)).expanduser().resolve()) if dir_ else None


def claude_watchers_json() -> str:
    """Return the maintenance, memory, ``[[watcher.custom]]`` and compaction keys of ``forks.json`` with each model a Claude Code one, as JSON."""
    from llm_prompts.install import _pi_agent_dir

    from ..config.settings import configured, configured_list

    config = with_overlay_watchers(read_config())
    claude_model = configured("watcher.claude_model")
    values = (
        memory_watcher()
        | work_watcher(str(claude_model))
        | agreeability_watcher(str(claude_model))
        | yappiness_watcher(str(claude_model))
        | {
            "workWatcherFlags": CLAUDE_WORK_FLAGS
            if configured("watcher.work")
            else None
        }
        | {
            "memoryWatcherModel": claude_model,
            "memoryDistill": configured("watcher.distill") or None,
            "memoryDistillBudgetUsd": configured("watcher.distill_budget_usd") or None,
            "maintenanceWatcher": configured("watcher.maintenance") or None,
            "watcherModel": claude_model,
            "frustrationWatcher": configured("watcher.frustration") or None,
            "frustrationWatcherModel": claude_model,
            "maintenanceDir": _maintenance_dir(),
            "maintenanceQueue": str(
                _pi_agent_dir() / "pi-context" / "maintenance-queue.jsonl"
            ),
            "watchers": [
                {key: value for key, value in each.items() if key != "claude_model"}
                | {"model": each.get("claude_model", claude_model)}
                for each in custom_watchers(config) or []
            ]
            or None,
            "ownRepos": configured_list("work.own_repos") or None,
            "compactTurns": configured("session.compact_turns"),
            "compactMinutes": configured("session.compact_minutes"),
            "cacheCompactTokens": configured("session.cache_compact_tokens"),
            "cacheCompactMinutes": configured("session.cache_compact_minutes"),
            "cacheMissTokens": configured("tuning.cache_miss_tokens"),
            "maxWork": configured("work.max_in_flight"),
            "maintenance": configured("maintenance.enabled") or None,
        }
    )
    return (
        json.dumps({key: value for key, value in values.items() if value is not None})
        + "\n"
    )


def contribute_setting() -> dict[str, object]:
    """Return the repos ``ContributeGuard`` manages and the template of its ready command, for pi's merge-queue wake note."""
    from llm_prompts.guards.pr.contribute import contribute_command

    return {
        "repos": [f"{OWNER}/{name}" for name in REPO_NAMES],
        "ready": contribute_command("ready", "{repo}", "{number}"),
    }


def fork_limits_json() -> str:
    """Return the settings pi-context reads as its JSON.

    These are the ``[forks]``, ``[work]`` and ``[context]`` limits, the ``[session]`` compaction thresholds,
    the file-length limits, the test-file pattern, the maintenance settings,
    and each ``[projects]`` key's work and file-length values.
    """
    from cline_hooks.quality.file_length import TEST_PATH, grown_limit

    from ..config.projects import project_overrides
    from ..config.settings import configured, configured_list

    config = with_overlay_watchers(read_config())
    projects = {
        str(root): pi
        for root, overrides in project_overrides(config).items()
        if (
            pi := {
                key: overrides[name]
                for name, key in PROJECT_KEYS.items()
                if name in overrides
            }
            | (
                {"maxGrownFileLines": grown_limit(int(lines))}
                if (lines := overrides.get("quality.max_file_lines")) is not None
                else {}
            )
        )
    }
    values = {
        "afkFactor": afk_factor(),
        "afkMaxWork": configured("afk.max_work"),
        "maxPendingAsks": configured("asks.max_pending"),
        "maxDiscovered": configured("work.max_discovered"),
        "afkMaxPendingAsks": configured("afk.max_pending_asks"),
        "maxLive": configured("forks.max_live"),
        "maxReaders": configured("forks.max_readers"),
        "ownBase": configured("forks.own_base"),
        "workspaceMarker": configured("forks.workspace_marker"),
        "workspaceCreate": configured("forks.workspace_create"),
        "workspaceRemove": configured("forks.workspace_remove"),
        "compactTurns": configured("session.compact_turns"),
        "compactMinutes": configured("session.compact_minutes"),
        "cacheCompactTokens": configured("session.cache_compact_tokens"),
        "cacheCompactMinutes": configured("session.cache_compact_minutes"),
        "compactTokens": configured("session.compact_tokens"),
        **{key: configured(name) for name, key in PROJECT_KEYS.items()},
        "testPath": TEST_PATH.pattern,
        "maxGrownFileLines": grown_limit(int(configured("quality.max_file_lines"))),
        "maintenance": configured("maintenance.enabled") or None,
        "maintenanceDir": _maintenance_dir(),
        "maintenanceWatcher": configured("watcher.maintenance") or None,
        "watcherModel": configured("watcher.maintenance_model") or None,
        "watcherBudgetUsd": configured("watcher.maintenance_budget_usd") or None,
        "frustrationWatcher": configured("watcher.frustration") or None,
        "frustrationWatcherModel": configured("watcher.frustration_model") or None,
        "frustrationWatcherBudgetUsd": configured("watcher.frustration_budget_usd")
        or None,
        **memory_watcher(),
        **work_watcher(),
        **agreeability_watcher(),
        **yappiness_watcher(),
        "memoryDistill": configured("watcher.distill") or None,
        "memoryDistillBudgetUsd": configured("watcher.distill_budget_usd") or None,
        "watcherExtensions": watcher_extensions(configured_list("watcher.extensions")),
        "watchers": [
            {key: value for key, value in each.items() if key != "claude_model"}
            for each in custom_watchers(config) or []
        ]
        or None,
        "ownRepos": configured_list("work.own_repos") or None,
        "branchTypes": configured_list("eta.branch_types") or None,
        "etaRecordTaskText": configured("eta.record_task_text") or None,
        "contribute": contribute_setting(),
        "mcpFullSchemaServers": configured_list("mcp.full_schema_servers") or None,
        "ceilingTokens": configured("context.ceiling_tokens"),
        "nudgeTokens": configured("context.nudge_tokens"),
        "paceMinutes": pace_minutes(configured("context.pace_minutes")),
        "foldShape": configured("context.fold_shape"),
        "warmForkMaxTokens": configured("tuning.warm_fork_max_tokens"),
        "resumeRewindTokens": configured("tuning.resume_rewind_tokens"),
        "trimStepTokens": configured("tuning.trim_step_tokens"),
        "maxLoadPerCore": configured("tuning.max_load_per_core"),
        "afkTargetForks": configured("tuning.afk_target_forks"),
        "cacheMissTokens": configured("tuning.cache_miss_tokens"),
        "collapseTurns": configured("output.collapse_turns") or None,
        "shellDirs": configured_list("tuning.shell_dirs") or None,
        "pinUserApproval": configured("work.pin_user_approval"),
        "requireTier": configured("forks.require_tier"),
        "bytesPerToken": BYTES_PER_TOKEN,
        "projects": projects or None,
    }
    return (
        json.dumps({key: value for key, value in values.items() if value is not None})
        + "\n"
    )


def migrate_checkpoint_settings(settings_file: Path) -> list[str]:
    """Copy each pi ``settings.json`` ``llmPrompts.checkpoint`` value into ``[context]`` of ``config.toml`` where that key is unset.

    Args:
        settings_file: The pi ``settings.json``. It is never written.

    Returns:
        A note for each value moved or ignored, or for a ``config.toml`` that changed while it was being written.
    """
    import tomlkit

    from ..config.edit import load_doc, save_doc

    try:
        old = json.loads(settings_file.read_text(encoding="utf-8"))["llmPrompts"][
            "checkpoint"
        ]
        values = {name: old[name] for name in CHECKPOINT_KEYS if name in old}
    except (OSError, ValueError, KeyError, TypeError):
        return []
    if not values:
        return []
    loaded = load_doc()
    table = loaded.doc.setdefault("context", tomlkit.table())
    notes = []
    for name, value in values.items():
        key = CHECKPOINT_KEYS[name]
        if key not in table:
            table[key] = value
            notes.append(f"Moved settings.json {name} to context.{key}.")
        elif table[key] != value:
            notes.append(
                f"settings.json {name} ignored, config.toml context.{key} wins."
            )
    if not notes:
        return []
    try:
        save_doc(loaded)
    except ExitReason:
        return [
            "config.toml changed while the settings.json checkpoint values moved, so they did not move. Rerun install."
        ]
    return [
        f"{note} Delete llmPrompts.checkpoint from settings.json." for note in notes
    ]


def migrated_fork_limits_json(settings_file: Path) -> str:
    """Log each config migration note.

    Returns:
        The ``fork_limits_json`` content.
    """
    for note in (
        *migrate_watcher_settings(),
        *migrate_own_repos(),
        *migrate_afk_max_in_flight(),
        *migrate_checkpoint_settings(settings_file),
    ):
        log("warn", note)
    return fork_limits_json()
