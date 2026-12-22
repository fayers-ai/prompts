"""The defaults of the pi extension settings, as the JSON file the extensions read."""

from __future__ import annotations

import json
from pathlib import Path

from llm_prompts.config.settings import SETTINGS
from llm_prompts.pi.context_settings import PI_SETTINGS

DEFAULTS_FILE = (
    Path(__file__).parents[2]
    / "prompts/pi/extensions/pi-context/settings-defaults.json"
)
"""The generated file ``installedSetting`` falls back to."""


def camel(key: str) -> str:
    """Return ``key`` as the camelCase name of its ``forks.json`` entry."""
    head, *rest = key.split("_")
    return head + "".join(part.title() for part in rest)


OTHER_SETTINGS = {
    "forks.max_live": "maxLive",
    "forks.max_readers": "maxReaders",
    "forks.own_base": "ownBase",
    "forks.workspace_marker": "workspaceMarker",
    "forks.workspace_create": "workspaceCreate",
    "forks.workspace_remove": "workspaceRemove",
    "forks.require_tier": "requireTier",
    "work.max_in_flight": "maxWork",
    "work.max_discovered": "maxDiscovered",
    "afk.max_work": "afkMaxWork",
    "asks.max_pending": "maxPendingAsks",
    "afk.max_pending_asks": "afkMaxPendingAsks",
    "output.collapse_turns": "collapseTurns",
    "work.pin_user_approval": "pinUserApproval",
}
"""The settings outside ``PI_SETTINGS`` that pi reads, by their ``forks.json`` key."""


def defaults_json() -> str:
    """Return each default pi reads by its ``forks.json`` key, as JSON."""
    values: dict[str, object] = {
        camel(key): list(value) if isinstance(value, tuple) else value
        for _, key, value, _ in PI_SETTINGS
    }
    for setting in SETTINGS:
        if key := OTHER_SETTINGS.get(f"{setting.table}.{setting.key}"):
            values[key] = setting.default
    return json.dumps(values, indent="\t") + "\n"


if __name__ == "__main__":
    DEFAULTS_FILE.write_text(defaults_json())
