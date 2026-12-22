"""Set the env vars llm-prompts turns on in Claude Code's settings."""

from __future__ import annotations

import json

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode

from llm_prompts.common.console import log
from llm_prompts.common.jsonfile import write_text_atomic
from llm_prompts.config.settings import configured
from llm_prompts.home import user_home
from llm_prompts.render.template import _read_text

_CODE_MODE = "CLAUDE_CODE_EXPERIMENTAL_CODE_MODE"


def try_set_claude_code_env() -> None:
    """Set the todo tools, and Code Mode if ``session.code_mode``, to 1 unless set."""
    settings_path = user_home() / ClaudeCode.base_path / ClaudeCode.settings_file
    try:
        settings = (
            json.loads(_read_text(settings_path)) if settings_path.exists() else {}
        )
    except json.JSONDecodeError:
        log("warn", "Could not parse Claude settings, skipping the Claude Code env.")
        return
    env = settings.get("env", {}) if isinstance(settings, dict) else None
    if not isinstance(env, dict):
        log("warn", "Unexpected Claude settings, skipping the Claude Code env.")
        return
    settings["env"] = env
    wanted = ["CLAUDE_CODE_ENABLE_TODO_TOOLS"]
    if configured("session.code_mode"):
        wanted.append(_CODE_MODE)
    if added := [name for name in wanted if name not in env]:
        env.update(dict.fromkeys(added, "1"))
        names = ", ".join(added)
        try:
            write_text_atomic(settings_path, json.dumps(settings, indent=2) + "\n")
        except OSError as error:
            log("warn", f"Could not set {names} in {settings_path}: {error}")
            return
        log("success", f"Set {names} to 1 in Claude Code settings.")
