"""Constants shared by the CLI commands."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from llm_prompts import telemetry_core
from llm_prompts.install import AGENT_CLASSES

if TYPE_CHECKING:
    from pathlib import Path


_AGENTS = tuple(AGENT_CLASSES)
_MEMORY_TOOL = "mcp-memory"
_OWN_TOOL = telemetry_core.OWN
_MEMORY_FLUSH_TIMEOUT_SECONDS = 10
_ARGPARSE_USAGE_ERROR = 2
_RUN_SETUP_TRACKED_TOOLS = telemetry_core.DEPENDENCIES
_UPDATE_RESUME_ENV = "LLM_PROMPTS_UPDATE_RESUME"
_PARTIAL_INSTALL_FAILURES = ("size_guard_failed", "pi_package_failed")
PARTIAL_UPDATE_EXIT = 3
_HELD_CAUSES = {
    "source_fetch_failed": "could not fetch upstream",
    "source_merge_failed": "could not merge upstream",
    "source_edits_held": "its uncommitted edits would not apply on the update",
    "source_release_failed": "could not move to the latest release",
    "source_cleanup_failed": "could not clean up the checkout",
    "copy_failed": "a worktree copy failed",
    "memory_move_failed": "could not move the memory database out of the old shared root",
    "old_layout_move_failed": "could not move its files out of the old shared root",
    "branch_gone": "a recorded branch is gone",
    "copy_blocked": "a worktree copy is blocked",
    "record_locked": "another contribute run holds the worktree record",
    "record_corrupt": "the worktree record is corrupt",
    "held_on_request": "it was held at its installed version on request",
    "held_source_needs_install": "a full install would fetch a held source",
    "tool_install_failed": "the install failed",
    "size_guard_failed": "a prompt is over its size limit",
    "pi_package_failed": "a pi package failed to install",
}
_INSTALLING_COMMANDS = frozenset({"install", "setup", "update"})
_URL_CREDENTIALS = re.compile(r"(://)[^/@\s]+@")
_FETCHED_REPOS: set[Path] = set()
