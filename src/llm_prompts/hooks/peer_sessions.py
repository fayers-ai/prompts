"""Cline-hooks plugin that lists the other Herdr agent sessions as a startup block."""

from __future__ import annotations

import json
import os
import re
import subprocess
from typing import TYPE_CHECKING

from cline_hooks.core.plugin import HooksPlugin, hookimpl
from cline_hooks.plugins.startup_blocks import StartupBlock

if TYPE_CHECKING:
    from collections.abc import Callable

_LIST_TIMEOUT_S = 3
_FIELD_MAX = 80
_UNSAFE = re.compile(r"[\x00-\x1f\x7f|]+")


def _run_json(command: list[str]) -> dict[str, object] | None:
    """Return a command's parsed JSON object output, or None when it fails."""
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=_LIST_TIMEOUT_S,
            check=True,
        )
        output = json.loads(done.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return output if isinstance(output, dict) else None


def _items(container: object, key: str) -> list[dict[str, object]]:
    """Return the dict entries of a JSON list field, ignoring other values."""
    value = container.get(key) if isinstance(container, dict) else None
    return [i for i in value if isinstance(i, dict)] if isinstance(value, list) else []


def _field(value: object) -> str:
    """Return a value as one short line, safe to show between ` | ` separators."""
    return _UNSAFE.sub(" ", str(value or "?")).strip()[:_FIELD_MAX] or "?"


def _row(*values: object) -> str:
    """Return the fields as one ` | `-separated row."""
    return " | ".join(_field(v) for v in values)


def _herdr_rows(own_pane: str) -> list[str] | None:
    """Return one row per other agent pane in the Herdr session."""
    output = _run_json(["herdr", "agent", "list"])
    if output is None:
        return None
    return [
        _row(
            a["pane_id"],
            a.get("name"),
            a.get("agent"),
            a.get("agent_status"),
            a.get("cwd"),
        )
        for a in _items(output.get("result"), "agents")
        if a.get("pane_id") and str(a["pane_id"]) != own_pane
    ]


def _hc_rows(own_terminal: str) -> list[str] | None:
    """Return one row per other live terminal that hc detects an agent in."""
    output = _run_json(["hc", "ls", "--json"])
    if output is None:
        return None
    return [
        _row(t["address"], t.get("agent"), t["status"], t.get("cwd"), t.get("where"))
        for t in _items(output, "terminals")
        if t.get("address")
        and str(t["address"]) != own_terminal
        and t.get("state") == "live"
        and t.get("status")
    ]


def _sources() -> list[tuple[str, str, Callable[[], list[str] | None]]]:
    """Return the label, header and lister of each source in this environment."""
    sources: list[tuple[str, str, Callable[[], list[str] | None]]] = []
    pane = os.environ.get("HERDR_PANE_ID", "")
    if os.environ.get("HERDR_ENV") == "1" and pane:
        sources.append(
            (
                "Herdr panes (`herdr agent list`)",
                "pane | name | agent | status | cwd",
                lambda: _herdr_rows(pane),
            )
        )
    if terminal := os.environ.get("HC_TERMINAL_ID"):
        sources.append(
            (
                "Herdr app terminals (`hc ls`)",
                "terminal | agent | status | cwd | where",
                lambda: _hc_rows(terminal),
            )
        )
    return sources


def _section(label: str, header: str, rows: list[str] | None) -> str:
    """Return one source's section, marking a failed listing as unavailable."""
    if rows is None:
        return f"{label}: unavailable, the command failed."
    return f"{label}:\n" + ("\n".join([header, *rows]) if rows else "none")


class PeerSessionsBlock(HooksPlugin):
    """Injects the other agent sessions running in Herdr or the Herdr app."""

    @hookimpl
    def startup_blocks(self, workspace_roots: list[str]) -> list[StartupBlock]:
        """Return the peer sessions block, or none outside Herdr."""
        del workspace_roots
        sources = _sources()
        if not sources:
            return []
        return [
            StartupBlock(
                title="Peer sessions",
                replaces="list the other agent sessions in Herdr at session start",
                body=lambda _: "\n".join(
                    _section(label, header, lister())
                    for label, header, lister in sources
                ),
                on_resume=True,
                order=6,
            )
        ]
