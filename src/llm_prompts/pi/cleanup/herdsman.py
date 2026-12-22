"""Remove the folders a retired pi-herdsman left in the tool checkouts."""

from __future__ import annotations

import json
import shutil
from typing import TYPE_CHECKING

from llm_prompts.common.cli.display_name import display_name
from llm_prompts.common.console import log
from llm_prompts.install import _npm_names, _package_source, _pi_agent_dir
from llm_prompts.tools.repos import TOOLS

if TYPE_CHECKING:
    from pathlib import Path

PACKAGE = "pi-herdsman"
STALE_DIR = ".pi-herdsman"


def remove_stale_herdsman_dirs(checkouts: dict[str, Path]) -> dict[str, Path]:
    """Remove each tool checkout's ``.pi-herdsman/`` unless pi lists pi-herdsman.

    Args:
        checkouts: Each local tool source's checkout, by tool name. Only the
            llm-prompts, cline-hooks and mcp-memory checkouts are cleaned.

    Returns:
        ``checkouts``, unchanged.
    """
    settings_path = _pi_agent_dir() / "settings.json"
    settings = json.loads(settings_path.read_text()) if settings_path.exists() else {}
    if PACKAGE in _npm_names(map(_package_source, settings.get("packages", []))):
        return checkouts
    for name, repo in checkouts.items():
        if name in TOOLS and (repo / STALE_DIR).is_dir():
            shutil.rmtree(repo / STALE_DIR)
            log("info", f"[{display_name(name)}] removed the stale {repo / STALE_DIR}")
    return checkouts
