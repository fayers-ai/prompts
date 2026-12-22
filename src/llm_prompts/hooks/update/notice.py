"""Tell a running main session once that an install changed the files it loaded."""

from __future__ import annotations

from contextlib import contextmanager, suppress
from dataclasses import replace
import fcntl
import hashlib
import json
import os
import time
from typing import TYPE_CHECKING, Any

from cline_hooks.core.plugin import (
    HookResult,
    UserFacingNote,
    is_subagent as _hooks_is_subagent,
)

from llm_prompts import home
from llm_prompts.common.jsonfile import write_json_atomic, write_text_atomic
from llm_prompts.hooks.update.pending import PendingChecks
from llm_prompts.render.core.features import session_features

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from pathlib import Path

_MAX_NAMES = 5
_KEPT_UPDATES = 20
_KEPT_SOURCES = frozenset({"compact", "resume"})


def _seen_path(task_id: str) -> Path:
    return home.state_dir("update-seen") / hashlib.sha256(task_id.encode()).hexdigest()


@contextmanager
def _locked(path: Path) -> Generator[None]:
    """Hold an exclusive lock beside a file across processes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(f"{path.name}.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _updates() -> list[dict[str, Any]]:
    try:
        data = json.loads(home.installed_update_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    updates = data.get("updates") if isinstance(data, dict) else None
    if not isinstance(updates, list):
        return []
    return [u for u in updates if isinstance(u, dict) and isinstance(u.get("gen"), int)]


def _latest(updates: list[dict[str, Any]]) -> int:
    return max((u["gen"] for u in updates), default=0)


def _cached_notice() -> dict[str, Any]:
    from llm_prompts.hooks.reinstall import _ReinstallDebouncer

    return _ReinstallDebouncer()._cache()  # ruff: ignore[private-member-access]


def _cached_versions() -> list[str]:
    """Return each cached update's header and changelog link, as a user sees them."""
    from llm_prompts.hooks.reinstall import _UPDATE_LIST_HEADER, _shorten_for_user

    messages = _cached_notice().get("messages", [])
    return [
        _shorten_for_user(m)
        for m in messages
        if isinstance(m, str) and _UPDATE_LIST_HEADER.match(m.split("\n")[0])
    ]


def settle_changes(
    changes: dict[tuple[str, str], dict[str, set[str]]],
    write_marker: bool,
) -> None:
    """Add an install's recorded changes to the session marker, then clear them.

    Args:
        changes: Names changed per (action, group), each with the targets it changed in.
        write_marker: Write the marker, when the install changed anything.
    """
    if write_marker and changes:
        by_target: dict[str, dict[str, set[str]]] = {}
        for (_, group), names in changes.items():
            for name, targets in names.items():
                for target in targets or {""}:
                    by_target.setdefault(target, {}).setdefault(group, set()).add(name)
        path = home.installed_update_path()
        with _locked(path):
            updates = _updates()
            updates.append(
                {
                    "gen": _latest(updates) + 1,
                    "at": time.time(),
                    "versions": _cached_versions(),
                    "changes": {
                        target: {
                            group: sorted(names) for group, names in groups.items()
                        }
                        for target, groups in by_target.items()
                    },
                }
            )
            write_json_atomic(path, {"updates": updates[-_KEPT_UPDATES:]})
    changes.clear()


def is_subagent(kwargs: dict[str, object]) -> bool:
    """Return True for a hook from a subagent, teammate or pi delegate."""
    return bool(_hooks_is_subagent(kwargs) or kwargs.get("agent_type"))


def _advice(frontend: str) -> str:
    return (
        "Only a session already running needs a reload. A new session loads "
        "them. Run reload_now at a safe point. With a large context, rewind or "
        "compact_now first, as a reload breaks the prompt cache."
        if "reload_now" in session_features(frontend)["tools"]
        else "Start a new session to load them."
    )


def _describe(groups: dict[str, list[str]], frontend: str) -> str:
    parts = []
    for group, names in sorted(groups.items()):
        shown = ", ".join(names[:_MAX_NAMES])
        hidden = len(names) - _MAX_NAMES
        more = f", and {hidden} more" if hidden > 0 else ""
        parts.append(f"{group} ({shown}{more})")
    return (
        "[update] `fai-prompts update` changed installed files since this session "
        f"loaded them: {'; '.join(parts)}. This session still uses the old ones. "
        + _advice(frontend)
    )


def _seen_at_start(updates: list[dict[str, Any]], task_id: str) -> int:
    """Return the generation a session starts on, before newer installs.

    Only a session with a pending update check of its own can have started
    before an install, so only that check's start time can mark one as unseen.
    """
    pending = PendingChecks().get(task_id)
    since = pending[1] if pending else None
    unseen = [u["gen"] for u in updates if since and u.get("at", 0) > since]
    return min(unseen) - 1 if unseen else _latest(updates)


def _mtime() -> int:
    try:
        return home.installed_update_path().stat().st_mtime_ns
    except OSError:
        return 0


def _unseen(
    updates: list[dict[str, Any]], seen: int, frontend: str
) -> tuple[dict[str, set[str]], list[str]]:
    """Return the changed names per group, and the version changes, after `seen`."""
    groups: dict[str, set[str]] = {}
    versions: list[str] = []
    for update in updates:
        if update["gen"] <= seen:
            continue
        versions += [v for v in update.get("versions") or [] if v not in versions]
        changes = update.get("changes")
        if not isinstance(changes, dict):
            continue
        for target in ("", frontend):
            for group, names in (changes.get(target) or {}).items():
                groups.setdefault(group, set()).update(names)
    return groups, versions


def _told(
    updates: list[dict[str, Any]], seen: int, frontend: str
) -> tuple[str, str] | None:
    """Return the note and user text for the updates after `seen`."""
    if seen < min(u["gen"] for u in updates) - 1:
        return (
            "[update] `fai-prompts update` installed more updates since this "
            "session loaded its files than this note can list. This session "
            "still uses the old ones. " + _advice(frontend),
            "",
        )
    groups, versions = _unseen(updates, seen, frontend)
    if not groups:
        return None
    return (
        _describe({g: sorted(n) for g, n in groups.items()}, frontend),
        "\n\n".join(versions),
    )


class InstalledUpdateNotice:
    """Track per session which install it was last told about.

    A session's record holds the last update generation it saw and the marker's
    mtime then, so a caught-up session reads no marker in a fresh hook worker.
    """

    def baseline(self, task_id: str, source: object = None) -> None:
        """Mark the installs a session starts on as already known to it.

        A compacted or resumed session keeps its record, so it still gets the
        updates it has not seen.
        """
        if not task_id:
            return
        path = _seen_path(task_id)
        with _locked(path):
            if source in _KEPT_SOURCES and _cursor(path) is not None:
                return
            updates = _updates()
            seen = _seen_at_start(updates, task_id)
            _record(path, seen, _mtime() if seen == _latest(updates) else 0)

    def note(
        self, task_id: str, frontend_name: Callable[[], str]
    ) -> tuple[str, str] | None:
        """Return the note, and its user text, for installs not yet told about, once."""
        if not task_id or not (mtime := _mtime()):
            return None
        path = _seen_path(task_id)
        if (cursor := _cursor(path)) and cursor[1] == mtime:
            return None
        with _locked(path):
            mtime = _mtime()
            updates = _updates()
            latest = _latest(updates)
            cursor = _cursor(path)
            if cursor is not None and latest <= cursor[0]:
                _record(path, cursor[0], mtime)
                return None
            _record(path, latest, mtime)
        if cursor is None:
            return None
        return _told(updates, cursor[0], frontend_name())

    def forget(self, task_id: str) -> None:
        """Drop an ended session's record."""
        if task_id:
            PendingChecks().drop(task_id)
            path = _seen_path(task_id)
            path.unlink(missing_ok=True)
            path.with_name(f"{path.name}.lock").unlink(missing_ok=True)


def _cursor(path: Path) -> tuple[int, int] | None:
    """Return a session's (last seen generation, marker mtime then), if recorded."""
    try:
        gen, _, mtime = path.read_text(encoding="utf-8").partition(" ")
        return int(gen), int(mtime or 0)
    except (OSError, ValueError):
        return None


def _record(path: Path, gen: int, mtime: int) -> None:
    with suppress(OSError):
        write_text_atomic(path, f"{gen} {mtime}")


class UpdateNoticeMixin:
    """Add the installed-update note to a main session's next tool result or prompt."""

    _update_notice: InstalledUpdateNotice | None = None

    def _handle_hook(self, hook_name: str, **kwargs: object) -> HookResult | None:
        """Handle the hook for the plugin this class is mixed into."""
        raise NotImplementedError

    def on_hook(self, hook_name: str, **kwargs: object) -> HookResult | None:
        """Run the plugin's hook, then add any installed-update note to its result.

        Args:
            hook_name: The hook event name.
            **kwargs: Hook-specific keyword arguments.

        Returns:
            The plugin's result, with the note added when one is due.
        """
        from llm_prompts.hooks.reinstall import _frontend_name, _is_headless

        result = self._handle_hook(hook_name, **kwargs)
        if (
            is_subagent(kwargs)
            or _is_headless(kwargs.get("headless"))
            or os.environ.get("PI_CONTEXT_HEADLESS") == "1"
        ):
            return result
        if self._update_notice is None:
            self._update_notice = InstalledUpdateNotice()
        task_id = str(kwargs.get("task_id", ""))
        if hook_name == "TaskStart":
            self._update_notice.baseline(task_id, kwargs.get("source"))
        elif hook_name in {"SessionEnd", "SubagentStop"}:
            self._update_notice.forget(task_id)
        elif hook_name in {"PostToolUse", "UserPromptSubmit"} and (
            told := self._update_notice.note(task_id, _frontend_name)
        ):
            note, user_text = told
            result = result or HookResult()
            user_notes = [*result.user_notes]
            if user_text:
                from llm_prompts.hooks.reinstall import _format_user_text

                user_notes.append(
                    UserFacingNote(user_text=_format_user_text(user_text))
                )
            return replace(result, notes=[*result.notes, note], user_notes=user_notes)
        return result
