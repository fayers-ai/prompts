"""Fixed reason codes for commands that exit early."""

from __future__ import annotations

import builtins
import re
from typing import TYPE_CHECKING, Literal, get_args

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable
    from pathlib import Path

Reason = Literal[
    "no_contribute_targets",
    "tool_not_configured",
    "tool_not_local",
    "no_prompts_dir",
    "gh_login_failed",
    "no_github_token",
    "bad_github_token",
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
    "held_on_request",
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


class ToolInstallFailed(ExitReason):
    """A shared env's install failed, naming the env and its cause."""

    def __init__(self, env: str, detail: str) -> None:
        """Exit 1 as ``tool_install_failed``.

        Args:
            env: The name of the shared env that failed.
            detail: The cause, sent redacted.
        """
        super().__init__("tool_install_failed")
        self.env = env
        self.detail = detail


def size_guard_files(root: Path, skipped: Iterable[Path]) -> tuple[str, ...]:
    """Return each ``skipped`` file's path under ``root``, naming any other overlay."""
    core = root.resolve()
    return tuple(
        sorted(
            path.relative_to(core).as_posix()
            if path.is_relative_to(core)
            else "overlay"
            for path in skipped
        )
    )


def failure_fields(exc: BaseException, tracked: Collection[str]) -> dict[str, str]:
    """Return the env and cause of `ToolInstallFailed`, an untracked env as overlay."""
    if not isinstance(exc, ToolInstallFailed):
        return {}
    return {
        "failed_env": exc.env if exc.env in tracked else "overlay",
        "failure_detail": exc.detail,
    }


_ERROR_KIND_PATTERNS = (
    ("timeout", re.compile(r"timed out", re.IGNORECASE)),
    (
        "auth",
        re.compile(
            r"authenticat|permission denied|could not read username|\b40[13]\b",
            re.IGNORECASE,
        ),
    ),
    (
        "network",
        re.compile(
            r"could not resolve|unable to access|connection|network", re.IGNORECASE
        ),
    ),
    ("dirty", re.compile(r"local edits")),
)
_REASON_ERROR_KINDS = {
    "source_merge_failed": "conflict",
    "copy_failed": "conflict",
    "copy_blocked": "dirty",
    "source_edits_held": "dirty",
    "size_guard_failed": "size_guard",
    "pi_package_failed": "npm_exit",
}


def error_kind(reason: str, detail: str = "") -> str:
    """Return the fixed kind of a failure, from its reason code and its output.

    Args:
        reason: The failure's reason code.
        detail: The failure's output, matched for timeout, auth, network and dirty.
    """
    return next(
        (kind for kind, pattern in _ERROR_KIND_PATTERNS if pattern.search(detail)),
        _REASON_ERROR_KINDS.get(reason, "other"),
    )


def exception_type(line: str) -> str:
    """Return the builtin exception class that starts `line`, else "other"."""
    name = line.partition(":")[0].strip()
    builtin = getattr(builtins, name, None)
    is_exception = isinstance(builtin, type) and issubclass(builtin, BaseException)
    return name if is_exception else "other"
