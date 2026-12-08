"""The pi-context ``forks.json`` content built from ``config.toml``."""

from __future__ import annotations

import json
from pathlib import Path

from ..tools.setup import read_config
from .afk import afk_factor

PROJECT_KEYS = {
    "work.max_in_flight": "maxWork",
    "work.afk_max_in_flight": "maxWorkAfk",
    "quality.max_file_lines": "maxFileLines",
}
"""The per-project settings pi-context reads, by their ``forks.json`` key."""


def fork_limits_json() -> str:
    """Return the settings pi-context reads as its JSON.

    These are the ``[forks]`` and ``[work]`` limits, the ``[session]`` compaction thresholds,
    the file-length limits, the test-file pattern, the maintenance settings,
    and each ``[projects]`` key's work and file-length values.
    """
    from cline_hooks.quality.file_length import TEST_PATH, grown_limit

    from ..config.projects import project_overrides
    from ..config.settings import configured

    config = read_config()
    limit = config.get("forks", {}).get("max_live")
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
        "maxLive": limit,
        "maxReaders": configured("forks.max_readers"),
        "compactTurns": configured("session.compact_turns"),
        "compactMinutes": configured("session.compact_minutes"),
        **{key: configured(name) for name, key in PROJECT_KEYS.items()},
        "testPath": TEST_PATH.pattern,
        "maxGrownFileLines": grown_limit(int(configured("quality.max_file_lines"))),
        "maintenance": configured("maintenance.enabled") or None,
        "maintenanceDir": str(Path(str(dir_)).expanduser())
        if (dir_ := configured("maintenance.dir"))
        else None,
        "maintenanceWatcher": configured("maintenance.watcher") or None,
        "watcherModel": configured("maintenance.watcher_model") or None,
        "watcherMemories": memories
        if (memories := configured("maintenance.watcher_memories")) != "off"
        else None,
        "watcherBudgetUsd": configured("maintenance.watcher_budget_usd") or None,
        "issueRepos": str(configured("work.issue_repos")).split() or None,
        "projects": projects or None,
    }
    return (
        json.dumps({key: value for key, value in values.items() if value is not None})
        + "\n"
    )
