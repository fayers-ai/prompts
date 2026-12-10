"""Fixed reason codes for commands that exit early."""

from __future__ import annotations

import builtins
from typing import Literal, get_args

Reason = Literal[
    "no_contribute_targets",
    "tool_not_configured",
    "tool_not_local",
    "no_prompts_dir",
    "gh_login_failed",
    "no_github_token",
    "no_github_remote",
    "no_push_access",
    "pr_list_failed",
    "uv_missing",
    "config_missing",
    "config_invalid",
    "config_changed",
    "config_no_tools",
    "config_exists",
    "invalid_tool_paths",
    "tool_install_failed",
    "tool_unstartable",
    "plugin_load_failed",
    "installed_edits",
    "source_migration_failed",
    "held_source_needs_install",
    "no_installed_agents",
    "copy_blocked",
    "copy_failed",
    "branch_gone",
    "source_fetch_failed",
    "source_release_failed",
    "source_cleanup_failed",
    "source_merge_failed",
    "source_edits_held",
    "record_locked",
    "record_corrupt",
    "manifest_corrupt",
    "update_running",
    "agent_config_missing",
    "invalid_size_declarations",
    "invalid_plugins",
    "partial_update",
    "other",
]
REASONS: tuple[str, ...] = get_args(Reason)
STOPPED_REASONS: frozenset[str] = frozenset(
    {
        "copy_blocked",
        "copy_failed",
        "branch_gone",
        "record_locked",
        "record_corrupt",
        "update_running",
    }
)


class ExitReason(SystemExit):
    """A non-zero exit that names why the command stopped."""

    def __init__(
        self,
        reason: Reason,
        message: str | None = None,
        code: int = 1,
        kind: str | None = None,
    ) -> None:
        """Exit with `code`, or exit 1 with `message` printed to stderr when given.

        Args:
            reason: The fixed code telemetry reports.
            message: Optional text shown to the user, never sent.
            code: The exit status when no message is given.
            kind: Optional fixed kind of the cause, sent as the error kind.
        """
        super().__init__(message or code)
        self.reason = reason
        self.kind = kind


def exception_type(line: str) -> str:
    """Return the builtin exception class that starts `line`, else "other"."""
    name = line.partition(":")[0].strip()
    builtin = getattr(builtins, name, None)
    is_exception = isinstance(builtin, type) and issubclass(builtin, BaseException)
    return name if is_exception else "other"
