"""Seed and track the default permissions in Claude Code's settings."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Any

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode

from llm_prompts.common.console import log
from llm_prompts.common.jsonfile import write_text_atomic
from llm_prompts.home import user_home
from llm_prompts.render.template import _read_text

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import Path

    from llm_prompts.render.manifest import ClaudePermissionState


_PERMISSION_LISTS = ("deny", "ask", "allow")


def _claude_default_permissions(prompt_dirs: Sequence[Path]) -> dict[str, list[str]]:
    """Collect the defaults declared by every ``claude-code/permissions.json``.

    Args:
        prompt_dirs: Core prompts directory, then overlay prompts directories.

    Returns:
        Rules by list name, each rule in one list only: the strictest list that
        declares it, in the order ``deny``, ``ask``, ``allow``.
    """
    declared = [
        json.loads(_read_text(fragment))
        for base in prompt_dirs
        if (fragment := base / ClaudeCode.name / "permissions.json").is_file()
    ]
    defaults: dict[str, list[str]] = {name: [] for name in _PERMISSION_LISTS}
    taken: set[str] = set()
    for name, rules in defaults.items():
        for fragment_rules in (d.get(name, []) for d in declared):
            rules.extend(r for r in dict.fromkeys(fragment_rules) if r not in taken)
            taken.update(rules)
    return defaults


def _text_digest(text: str) -> str:
    """Return the SHA-256 hex digest of ``text``."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _settled_claude_permissions(
    state: ClaudePermissionState | None, text: str | None
) -> dict[str, list[str]]:
    """Return the rules llm-prompts owns in a settings file.

    A pending rule counts as owned only when the file's content is exactly what
    the interrupted run was about to write.

    Args:
        state: Rules the manifest records for the file.
        text: Current content of the file, or None when it is missing.
    """
    owned = state["owned"] if state else {}
    committed = (
        state is not None
        and text is not None
        and state.get("digest") == _text_digest(text)
    )
    pending = state["pending"] if committed and state else {}
    return {
        name: [*owned.get(name, []), *pending.get(name, [])]
        for name in _PERMISSION_LISTS
    }


def _with_claude_state(
    states: dict[str, ClaudePermissionState],
    path: str,
    owned: dict[str, list[str]],
    pending: dict[str, list[str]] | None = None,
    digest: str = "",
) -> dict[str, ClaudePermissionState]:
    """Return ``states`` with one settings file's rules replaced.

    A file left with no rules is dropped.

    Args:
        states: Rules the manifest records, by resolved settings path.
        path: Resolved settings path to replace.
        owned: Rules llm-prompts owns in the file.
        pending: Rules about to be written.
        digest: Digest of the content the file holds once the pending rules are written.
    """
    state: ClaudePermissionState = {
        "owned": {name: rules for name, rules in owned.items() if rules},
        "pending": {name: rules for name, rules in (pending or {}).items() if rules},
    }
    if state["pending"]:
        state["digest"] = digest
    others = {key: value for key, value in states.items() if key != path}
    return {**others, path: state} if state["owned"] or state["pending"] else others


def claude_permission_lists(
    settings: object, names: Iterable[str]
) -> dict[str, list[str]] | None:
    """Return the permissions dict, or None if it or a named list has the wrong type."""
    if not isinstance(settings, dict):
        return None
    permissions = settings.setdefault("permissions", {})
    if not isinstance(permissions, dict):
        return None
    if not all(isinstance(permissions.get(name, []), list) for name in names):
        return None
    return permissions


def read_claude_permissions(path: Path, names: Iterable[str]) -> dict[str, Any] | None:
    """Return the parsed Claude settings, or None with a warning if unusable."""
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        log("warn", f"Could not parse {path}, leaving it alone.")
        return None
    if claude_permission_lists(settings, names) is None:
        log("warn", f"Unexpected permissions in {path}, leaving it alone.")
        return None
    result: dict[str, Any] = settings
    return result


def _seed_claude_permissions(
    prompt_dirs: Sequence[Path], previous: dict[str, ClaudePermissionState] | None
) -> dict[str, ClaudePermissionState] | None:
    """Add the default permission rules that Claude Code settings lack.

    A rule the user already lists in any of the three lists is left alone. A rule
    added by an earlier run is not added again, in any list, so a rule the user
    removed stays gone. The manifest lists new rules as pending, with the digest
    of the content about to be written, before the settings file changes, and as
    owned after. A later run owns a pending rule only when the file still has
    that content, so a rule the user adds after an interrupted run is never claimed.

    Args:
        prompt_dirs: Core prompts directory, then overlay prompts directories.
        previous: Rules the manifest records, by resolved settings path.

    Returns:
        The rules llm-prompts manages, by resolved settings path, or ``previous``
        when the settings could not be read.
    """
    from llm_prompts.render.manifest import record_claude_permissions

    settings_path = (user_home() / ".claude" / "settings.json").resolve()
    key = str(settings_path)
    states = previous or {}
    text = _read_text(settings_path) if settings_path.exists() else None
    try:
        settings = json.loads(text) if text is not None else {}
    except json.JSONDecodeError:
        log("warn", "Could not parse Claude settings, skipping default permissions.")
        return previous
    permissions = claude_permission_lists(settings, _PERMISSION_LISTS)
    if permissions is None:
        log("warn", "Unexpected Claude settings, skipping default permissions.")
        return previous
    owned = _settled_claude_permissions(states.get(key), text)
    settled = _with_claude_state(states, key, owned)
    known = {
        rule for lists in (permissions, owned) for r in lists.values() for rule in r
    }
    new: dict[str, list[str]] = {name: [] for name in _PERMISSION_LISTS}
    for name, rules in _claude_default_permissions(prompt_dirs).items():
        for rule in rules:
            if rule not in known:
                new[name].append(rule)
    if not any(new.values()):
        return settled or None
    for name, rules in new.items():
        if rules:
            permissions.setdefault(name, []).extend(rules)
    written = json.dumps(settings, indent=2) + "\n"
    record_claude_permissions(
        _with_claude_state(states, key, owned, new, _text_digest(written))
    )
    try:
        write_text_atomic(settings_path, written)
    except OSError as error:
        log("warn", f"Could not seed permissions in {settings_path}: {error}")
        record_claude_permissions(settled or None)
        return settled or None
    log("success", "Added default permissions to Claude Code settings.")
    added = {name: [*owned[name], *new[name]] for name in _PERMISSION_LISTS}
    final = _with_claude_state(states, key, added)
    record_claude_permissions(final)
    return final
