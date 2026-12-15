"""Install and remove the llm-prompts Claude Code status line."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from llm_prompts.common.console import log
from llm_prompts.common.jsonfile import write_json_atomic
from llm_prompts.home import user_home

if TYPE_CHECKING:
    from pathlib import Path

_CLAUDE_STATUSLINE = "llm-prompts-statusline.js"


def install_claude_statusline(source: Path) -> None:
    """Set Claude Code's statusLine to the script at ``source``, if none is set."""
    if not source.is_file():
        return
    claude_dir = user_home() / ".claude"
    settings_path = claude_dir / "settings.json"
    settings: dict[str, Any] = {}
    if settings_path.exists():
        try:
            settings = json.loads(settings_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            log("warn", "Could not parse Claude settings, skipping the status line.")
            return
        if not isinstance(settings, dict):
            log("warn", "Unexpected Claude settings, skipping the status line.")
            return
    script = claude_dir / _CLAUDE_STATUSLINE
    line = settings.get("statusLine")
    if line is not None:
        if isinstance(line, dict) and line.get("command") == f"node {script}":
            script.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
        return
    claude_dir.mkdir(parents=True, exist_ok=True)
    script.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    settings["statusLine"] = {"type": "command", "command": f"node {script}"}
    write_json_atomic(settings_path, settings)
    log("success", "Set the Claude Code status line.")


def remove_claude_statusline() -> None:
    """Remove the statusLine and script fai-prompts installed, not any other."""
    claude_dir = user_home() / ".claude"
    script = claude_dir / _CLAUDE_STATUSLINE
    settings_path = claude_dir / "settings.json"
    if settings_path.exists():
        try:
            settings = json.loads(settings_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return
        if not isinstance(settings, dict):
            return
        line = settings.get("statusLine")
        if isinstance(line, dict) and line.get("command") == f"node {script}":
            del settings["statusLine"]
            write_json_atomic(settings_path, settings)
            log("success", "Removed the Claude Code status line.")
        else:
            return
    script.unlink(missing_ok=True)
