"""Record the actuals row of a Claude Code subagent that stopped."""

from __future__ import annotations

import json
import subprocess
import time
from typing import Any

from llm_prompts.config.settings import configured

from .table import actuals_file


def record_stop(agent_id: str) -> None:
    """Add the row for ``agent_id`` from its progress file and rebuild the table.

    The Claude Code mod writes the progress file as the agent runs. An agent
    with no progress file is not a fork and adds no row.
    """
    progress = actuals_file().parent / "running" / f"{agent_id}.json"
    try:
        running: dict[str, Any] = json.loads(progress.read_text())
        progress.unlink()
    except (OSError, ValueError):
        return
    now = time.time() * 1000
    row = {
        "ts": int(now),
        "run": agent_id,
        "key": running["key"],
        "outcome": running["outcome"],
        "turns": running["turns"],
        "tokens": running["tokens"],
        "wallMs": int(now - running["startedAt"]),
        "estimate": running["estimate"],
    }
    fields = ["taskChars"]
    if configured("eta.record_task_text"):
        fields.append("task")
    for field in fields:
        if field in running:
            row[field] = running[field]
    with actuals_file().open("a") as actuals:
        actuals.write(json.dumps(row) + "\n")
    subprocess.Popen(
        ["fai-prompts", "eta", "build"],  # ruff: ignore[start-process-with-partial-path]
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
