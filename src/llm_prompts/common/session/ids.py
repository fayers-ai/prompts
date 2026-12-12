"""Keep the `$session_id` of each agent session across its hook processes."""

from __future__ import annotations

import contextlib
import hashlib
import os
from typing import TYPE_CHECKING
import uuid

from llm_prompts import (
    home,
    tool_paths,
)
from llm_prompts.common.session import tag

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

_SESSIONS_KEPT = 50


def _folder() -> Path:
    """Return the folder holding one id file per session."""
    return tool_paths.tool_dir(home.TOOL, "state") / "session-ids"


def _file(task_id: str) -> Path:
    """Return the file holding the id of the session ``task_id``."""
    return _folder() / hashlib.sha256(task_id.encode()).hexdigest()[:32]


def lookup(task_id: str) -> str | None:
    """Return the id of the session ``task_id``, or None when it has none."""
    if not task_id:
        return None
    try:
        text = _file(task_id).read_text(encoding="utf-8").strip()
        uuid.UUID(text)
    except (OSError, ValueError):
        return None
    return text


def start(task_id: str, *, fresh: bool) -> str | None:
    """Return the id of the session ``task_id``, giving a fresh start a new one.

    Args:
        task_id: The agent's session id. An empty id has no session id.
        fresh: Whether the session starts anew.
            A resumed or compacted session keeps its id.
    """
    if not task_id:
        return None
    if not fresh and (known := lookup(task_id)):
        return known
    session_id = tag.uuid7()
    path = _file(task_id)
    try:
        _write(path, session_id)
    except OSError:
        return None
    return session_id


def _write(path: Path, session_id: str) -> None:
    """Write ``session_id`` to ``path`` atomically and prune old id files."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(f".{os.getpid()}.tmp")
    pending.write_text(session_id, encoding="utf-8")
    pending.replace(path)
    _prune(path.parent)


def _prune(folder: Path) -> None:
    """Delete the oldest id files beyond the newest ``_SESSIONS_KEPT``."""
    files = sorted(folder.iterdir(), key=lambda f: f.stat().st_mtime, reverse=True)
    for stale in files[_SESSIONS_KEPT:]:
        stale.unlink(missing_ok=True)


@contextlib.contextmanager
def bound(session_id: str | None) -> Generator[None]:
    """Tag the events this process sends in the block with ``session_id``.

    None leaves them untagged.
    """
    previous = os.environ.get(tag.ENV)
    if session_id:
        os.environ[tag.ENV] = session_id
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(tag.ENV, None)
        else:
            os.environ[tag.ENV] = previous
