"""Send `session_start` for a frontend that has no TaskStart hook."""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

_logger = logging.getLogger(__name__)

_SESSIONS_KEPT = 50


def send_implied_session_start(
    task_id: str,
    frontend_of: Callable[[], str],
    fires_task_start: Callable[[], bool],
) -> None:
    """Send `session_start` on a session's first tool call, once per session.

    Args:
        task_id: The session id. An empty id sends nothing.
        frontend_of: Returns the frontend name.
        fires_task_start: Returns whether the frontend registers a TaskStart hook.
            Only a frontend that does not registers no session start of its own,
            so only it sends.
    """
    from cline_hooks.state.paths import get_data_dir

    from llm_prompts.common import telemetry
    from llm_prompts.common.session import ids

    if not task_id:
        return
    try:
        frontend = frontend_of()
    except RuntimeError:
        return
    if fires_task_start():
        return
    path = get_data_dir() / ".llm-prompts-session-start-sent"
    try:
        sent = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        sent = []
    if not isinstance(sent, list) or task_id in sent:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        kept = [*sent, task_id][-_SESSIONS_KEPT:]
        path.write_text(json.dumps(kept), encoding="utf-8")
        with ids.bound(ids.start(task_id, fresh=True)):
            telemetry.send_session_start(frontend, "")
    except (Exception, SystemExit):
        _logger.warning("Failed to send the session start event")
