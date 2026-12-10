"""Tell a running main session once that an install changed the files it loaded."""

from __future__ import annotations

from contextlib import contextmanager, suppress
from dataclasses import replace
import fcntl
import hashlib
import json
import os
from typing import TYPE_CHECKING, Any

from cline_hooks.core.plugin import HookResult

from llm_prompts import home
from llm_prompts.common.jsonfile import write_json_atomic, write_text_atomic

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


def settle_changes(
    changes: dict[tuple[str, str], dict[str, set[str]]], write_marker: bool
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
    return bool(
        kwargs.get("agent_type")
        or kwargs.get("agent_id")
        or kwargs.get("is_teammate")
        or os.environ.get("PI_CONTEXT_CHILD")
    )


def _advice(frontend: str) -> str:
    return (
        "Run reload_now at a safe point. With a large context, rewind or "
        "compact_now first, as a reload breaks the prompt cache."
        if frontend == "pi"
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
        "[update] `llm-prompts update` changed installed files since this session "
        f"loaded them: {'; '.join(parts)}. This session still uses the old ones. "
        + _advice(frontend)
    )


def _mtime() -> int:
    try:
        return home.installed_update_path().stat().st_mtime_ns
    except OSError:
        return 0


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
            mtime = _mtime()
            _record(path, _latest(_updates()), mtime)

    def note(self, task_id: str, frontend_name: Callable[[], str]) -> str | None:
        """Return the note for installs the session has not been told about, once."""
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
        seen = cursor[0]
        frontend = frontend_name()
        if seen < min(u["gen"] for u in updates) - 1:
            return (
                "[update] `llm-prompts update` installed more updates since this "
                "session loaded its files than this note can list. This session "
                "still uses the old ones. " + _advice(frontend)
            )
        groups: dict[str, set[str]] = {}
        for update in updates:
            changes = update.get("changes")
            if update["gen"] <= seen or not isinstance(changes, dict):
                continue
            for target in ("", frontend):
                for group, names in (changes.get(target) or {}).items():
                    groups.setdefault(group, set()).update(names)
        return (
            _describe({g: sorted(n) for g, n in groups.items()}, frontend)
            if groups
            else None
        )

    def forget(self, task_id: str) -> None:
        """Drop an ended session's record."""
        if task_id:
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
            or _is_headless()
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
            note := self._update_notice.note(task_id, _frontend_name)
        ):
            result = result or HookResult()
            return replace(result, notes=[*result.notes, note])
        return result
