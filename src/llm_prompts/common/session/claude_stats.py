"""The `session_end` event, and the fai mod's totals sent as a `pi_session` event."""

from __future__ import annotations

import json
from pathlib import Path
import re

from llm_prompts.common import telemetry
from llm_prompts.render.core.features import session_features


def send_mod_totals(root: str) -> None:
    """Send and remove the fai mod's totals file of the session in ``root``, if any."""
    key = re.sub(r"[^A-Za-z0-9]", "-", root)
    totals = Path.home() / ".claude" / f"fai-session-stats-{key}.json"
    if not totals.is_file():
        return
    text = totals.read_text(encoding="utf-8")
    totals.unlink()
    stats = json.loads(text)
    telemetry.send_session({**stats, "role": "main", "forkMode": "main"})


def send_session_end(
    frontend: str, counts: dict[str, dict[str, int]], root: str
) -> None:
    """Send `session_end` with ``counts``, then the fai mod's totals of ``root``.

    The totals are sent only where ``frontend`` has the ``session-stats`` feature.
    """
    telemetry.send_session_end(frontend, counts)
    if "session-stats" in session_features(frontend)["features"]:
        send_mod_totals(root)
