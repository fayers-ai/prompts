"""Record how the last automatic update ended, for the session that started it."""

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING

from cline_hooks.core.plugin import HookResult, UserFacingNote

from llm_prompts import home
from llm_prompts.guards.gate import session_frontend
from llm_prompts.render.core.features import session_features

if TYPE_CHECKING:
    from pathlib import Path


def _file() -> Path:
    return home.update_lock_path().parent / "auto-update-result.json"


def record(reason: str | None, version: str = "") -> None:
    """Record that the update failed with ``reason`` or finished at ``version``."""
    path = _file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"ended": time.time(), "reason": reason, "version": version}),
        encoding="utf-8",
    )


def reload_step() -> str:
    """Return the step that loads an update, by what the session frontend has."""
    if "reload_now" in session_features(session_frontend())["tools"]:
        return "Run reload_now"
    return "Start a new session"


def note_since(since: float) -> str | None:
    """Return the note for an update that ended after ``since``, or None."""
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
        if float(data["ended"]) < since:
            return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if data.get("reason"):
        return f"The automatic update failed: {data['reason']}"
    version = data.get("version")
    return (
        f"The automatic update finished (llm-prompts {version}). "
        f"{reload_step()} to use it."
        if version
        else f"The automatic update finished. {reload_step()} to use it."
    )


class UpdateEndWatch:
    """Reports once, to the session that saw an update start, that it has ended."""

    def __init__(self) -> None:
        self._since: float | None = None

    def arm(self, since: float | None = None) -> None:
        """Wait for an update that ends after ``since``, by default from now on."""
        self._since = time.time() if since is None else since

    def result(self) -> HookResult | None:
        """Return the end note once the awaited update has ended, else None."""
        if self._since is None or not (note := note_since(self._since)):
            return None
        self._since = None
        return HookResult(notes=[note], user_notes=[UserFacingNote(user_text=note)])
