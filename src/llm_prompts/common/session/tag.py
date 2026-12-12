"""Make and apply the `$session_id` that groups the events of one agent session."""

from __future__ import annotations

import os
import time
from typing import Any
import uuid

ENV = "LLM_PROMPTS_SESSION_ID"


def uuid7() -> str:
    """Return a new UUIDv7, the id format PostHog expects for `$session_id`."""
    value = (time.time_ns() // 1_000_000) << 80 | int.from_bytes(os.urandom(10))
    value = value & ~(0xF << 76) | 7 << 76
    value = value & ~(0x3 << 62) | 2 << 62
    return str(uuid.UUID(int=value))


def tagged(event: dict[str, Any]) -> dict[str, Any]:
    """Return ``event`` tagged with this process's `$session_id`, if it has none."""
    properties = event.get("properties", {})
    session_id = os.environ.get(ENV, "")
    try:
        uuid.UUID(session_id)
    except ValueError:
        return event
    if "$session_id" in properties:
        return event
    return {**event, "properties": {**properties, "$session_id": session_id}}
