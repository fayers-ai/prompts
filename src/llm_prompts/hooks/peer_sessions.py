"""Cline-hooks plugin that lists the other Herdr agent sessions as a startup block."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import time
from typing import TYPE_CHECKING

from cline_hooks.core.plugin import HookResult, hookimpl
from fai_core.definitions.signal.notifiers.herdr import Herdr

from llm_prompts.guards.gate import UpdateSafePlugin
from llm_prompts.guards.session.startup_blocks import StartupBlock

if TYPE_CHECKING:
    from collections.abc import Callable

_LIST_TIMEOUT_S = 3
_FIELD_MAX = 80
_UNSAFE = re.compile(r"[\x00-\x1f\x7f|]+")


def _run_json(
    command: list[str], timeout: float = _LIST_TIMEOUT_S
) -> dict[str, object] | None:
    """Return a command's parsed JSON object output, or None when it fails."""
    if timeout <= 0:
        return None
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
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
    output = _run_json([Herdr.name, "agent", "list"])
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


def _agent_cwd(terminal: dict[str, object], deadline: float) -> object:
    """Return the cwd of a terminal's foreground agent, else its launch cwd."""
    output = _run_json(
        ["hc", "get", str(terminal["address"]), "--json"], deadline - time.monotonic()
    )
    foreground = output.get("foreground") if output else None
    cwd = foreground.get("cwd") if isinstance(foreground, dict) else None
    return cwd or terminal.get("cwd")


def _hc_rows(own_terminal: str) -> list[str] | None:
    """Return one row per other live terminal that hc detects an agent in."""
    from concurrent.futures import ThreadPoolExecutor

    deadline = time.monotonic() + _LIST_TIMEOUT_S
    output = _run_json(["hc", "ls", "--json"])
    if output is None:
        return None
    terminals = [
        t
        for t in _items(output, "terminals")
        if t.get("address")
        and str(t["address"]) != own_terminal
        and t.get("state") == "live"
        and t.get("status")
    ]
    with ThreadPoolExecutor() as pool:
        cwds = list(pool.map(lambda t: _agent_cwd(t, deadline), terminals))
    return [
        _row(t["address"], t.get("agent"), t["status"], cwd, t.get("where"))
        for t, cwd in zip(terminals, cwds, strict=True)
    ]


_STARTS_MAX_AGE_S = 24 * 3600


def _starts_dir() -> Path:
    """Return the directory where each main session records its start."""
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(state) / "llm-prompts" / "peer-starts"


def _own_name() -> str:
    """Return a short name for this session from its Herdr ids, else empty."""
    return os.environ.get("HERDR_PANE_ID") or os.environ.get("HC_TERMINAL_ID") or ""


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


class PeerSessionsBlock(UpdateSafePlugin):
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

    def __init__(self) -> None:
        """Track each main session's start time and the starts it was told."""
        self._started: dict[str, float] = {}
        self._told: dict[str, set[str]] = {}

    def on_hook(self, hook_name: str, **kwargs: object) -> HookResult | None:
        """Record a main session start, and tell running main sessions of newer ones.

        Args:
            hook_name: The hook event name.
            **kwargs: Hook-specific keyword arguments.

        Returns:
            A HookResult with a note naming each newly started main session,
            otherwise None.
        """
        from .update.notice import is_subagent

        task_id = str(kwargs.get("task_id", ""))
        if not task_id or is_subagent(kwargs):
            return None
        directory = _starts_dir()
        if hook_name == "TaskStart":
            now = time.time()
            self._started[task_id] = now
            self._told[task_id] = set()
            try:
                directory.mkdir(parents=True, exist_ok=True)
                (directory / f"{task_id}.json").write_text(
                    json.dumps(
                        {"cwd": str(Path.cwd()), "name": _own_name(), "started": now}
                    ),
                    encoding="utf-8",
                )
            except OSError:
                pass
            return None
        if hook_name == "SessionEnd":
            self._started.pop(task_id, None)
            self._told.pop(task_id, None)
            (directory / f"{task_id}.json").unlink(missing_ok=True)
            return None
        if hook_name not in {"PostToolUse", "UserPromptSubmit"}:
            return None
        if task_id not in self._started:
            return None
        notes = self._new_starts(directory, task_id)
        return HookResult(notes=notes) if notes else None

    def _new_starts(self, directory: Path, task_id: str) -> list[str]:
        """Return a note for each main session that started after this one, once."""
        own, told = self._started[task_id], self._told[task_id]
        now = time.time()
        notes: list[str] = []
        for file in sorted(directory.glob("*.json")) if directory.is_dir() else []:
            try:
                info = json.loads(file.read_text(encoding="utf-8"))
                started = float(info["started"])
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if now - started > _STARTS_MAX_AGE_S:
                file.unlink(missing_ok=True)
                continue
            if file.stem == task_id or started <= own or file.stem in told:
                continue
            told.add(file.stem)
            notes.append(
                "A new main session started: "
                f"{_field(info.get('name') or file.stem)} in {_field(info.get('cwd'))}."
            )
        return notes
