"""Remember which sessions still wait on the update check they started."""

from __future__ import annotations

import hashlib
import json
import time
from typing import TYPE_CHECKING

from llm_prompts import home
from llm_prompts.common.jsonfile import write_json_atomic

if TYPE_CHECKING:
    from pathlib import Path

    from llm_prompts.hooks.reinstall import _ReinstallDebouncer


class PendingChecks:
    """Hold each session's installed versions and the start time of its update check."""

    def __init__(self, directory: Path | None = None) -> None:
        self._directory = directory or home.state_dir("update-pending")

    def _file(self, task_id: str) -> Path:
        return self._directory / hashlib.sha256(task_id.encode()).hexdigest()

    def arm(self, task_id: str, fingerprint: str) -> None:
        """Record that the session's check started now."""
        if task_id:
            self._directory.mkdir(parents=True, exist_ok=True)
            write_json_atomic(
                self._file(task_id), {"fingerprint": fingerprint, "since": time.time()}
            )

    def get(self, task_id: str) -> tuple[str, float] | None:
        """Return the (fingerprint, start time) of the session's pending check."""
        try:
            data = json.loads(self._file(task_id).read_text(encoding="utf-8"))
            return str(data["fingerprint"]), float(data["since"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def drop(self, task_id: str) -> None:
        """Forget the session's check."""
        self._file(task_id).unlink(missing_ok=True)

    def claim(
        self, task_id: str, debouncer: _ReinstallDebouncer
    ) -> tuple[list[str], str, float] | None:
        """Return what the session's check cached, and stop waiting for it."""
        if not (pending := self.get(task_id)):
            return None
        fingerprint, since = pending
        if debouncer._cache().get("at", 0) < since:  # ruff: ignore[private-member-access]
            return None
        self.drop(task_id)
        messages = debouncer.cached_notice(fingerprint)
        if debouncer.was_shown(task_id, messages):
            return None
        debouncer.record_shown(task_id, messages)
        return messages, fingerprint, since
