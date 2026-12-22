"""Install and remove the llm-prompts Claude Code status line."""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING, Any

from fai_core import InstallKind
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode

from llm_prompts.common.console import log
from llm_prompts.common.jsonfile import write_json_atomic
from llm_prompts.home import is_rooted, user_home
from llm_prompts.install.permissions import settings_in

if TYPE_CHECKING:
    from pathlib import Path

    from fai_core import Frontend

_CLAUDE_STATUSLINE = "llm-prompts-statusline.js"


def install_claude_statusline(
    source: Path, frontend: type[Frontend] = ClaudeCode
) -> None:
    """Set the statusLine of ``frontend`` to the script at ``source``, if unset."""
    if not source.is_file():
        return
    claude_dir = frontend.install_dirs(user_home(), {} if is_rooted() else os.environ)[
        InstallKind.STATUSLINE
    ]
    settings_path = settings_in(frontend, claude_dir)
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


def remove_claude_statusline(frontend: type[Frontend] = ClaudeCode) -> None:
    """Remove the statusLine and script fai-prompts installed, not any other."""
    claude_dir = frontend.install_dirs(user_home(), {} if is_rooted() else os.environ)[
        InstallKind.STATUSLINE
    ]
    script = claude_dir / _CLAUDE_STATUSLINE
    settings_path = settings_in(frontend, claude_dir)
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
