"""The token totals and wait times a pi session reports, named only from fixed lists."""

from __future__ import annotations

from typing import Any

_SESSION_TOOLS = (
    *("read", "bash", "edit", "write", "grep", "find", "ls", "codemode", "process"),
    *("fork", "fork_resume", "fork_steer", "fork_cancel", "consult", "checkpoint"),
    *("web_search", "fetch_content", "get_search_content", "compact_now"),
)
_FORK_TOOLS = ("fork", "fork_resume", "fork_steer", "fork_cancel")
_SHELL_BINARIES = (
    *("git", "gh", "uv", "just", "pnpm", "npm", "node", "python", "pytest", "ruff"),
    *("llm-prompts", "rg", "grep", "find", "ls", "cat", "jq", "sleep", "docker"),
    *("make", "cargo", "go", "curl", "mkdir", "rm", "cp", "mv", "cd", "echo", "sed"),
)
_OTHER = "other"


def _wait_seconds(
    waits: dict[str, float], allowed: tuple[str, ...]
) -> dict[str, float]:
    """Return seconds waited per name, with a name not in ``allowed`` as "other"."""
    seconds: dict[str, float] = {}
    for name, ms in waits.items():
        key = name if name in allowed else _OTHER
        seconds[key] = seconds.get(key, 0) + float(ms)
    return {key: round(ms / 1000, 2) for key, ms in seconds.items()}


def speed_properties(stats: dict[str, Any]) -> dict[str, Any]:
    """Return a pi session's token totals and seconds waited per tool and program."""
    tool_ms: dict[str, float] = stats.get("toolMs") or {}
    return {
        "input_tokens": int(stats.get("inputTokens", 0)),
        "output_tokens": int(stats.get("outputTokens", 0)),
        "cache_write_tokens": int(stats.get("cacheWriteTokens", 0)),
        "tool_wait_s": _wait_seconds(tool_ms, _SESSION_TOOLS),
        "shell_wait_s": _wait_seconds(stats.get("shellMs") or {}, _SHELL_BINARIES),
        "fork_wait_s": round(
            sum(ms for name, ms in tool_ms.items() if name in _FORK_TOOLS) / 1000, 2
        ),
    }
