"""The token totals and wait times a pi session reports, named only from fixed lists."""

from __future__ import annotations

from typing import Any

_SESSION_TOOLS = (
    *("read", "bash", "edit", "write", "grep", "find", "ls", "codemode", "process"),
    *("fork", "fork_resume", "fork_steer", "fork_cancel", "consult", "checkpoint"),
    *("web_search", "fetch_content", "get_search_content", "compact_now"),
)
_CLAUDE_TOOLS = (
    *("Bash", "Read", "Edit", "Write", "Grep", "Glob", "Task", "Agent"),
    *("WebFetch", "WebSearch"),
)
_TOOLS = (*_SESSION_TOOLS, *_CLAUDE_TOOLS)
_TOKEN_KINDS = ("input", "output", "cache_write")
_FORK_TOOLS = ("fork", "fork_resume", "fork_steer", "fork_cancel")
_SHELL_BINARIES = (
    *("git", "gh", "uv", "just", "pnpm", "npm", "node", "python", "pytest", "ruff"),
    *("fai-prompts", "llm-prompts", "rg", "grep", "find", "ls", "cat", "jq"),
    *("sleep", "docker"),
    *("make", "cargo", "go", "curl", "mkdir", "rm", "cp", "mv", "cd", "echo", "sed"),
)
_OTHER = "other"
_MAX_WAIT_MS = 30 * 24 * 3600 * 1000
_MAX_TOKENS = 10**12


def _bounded(value: object, limit: int) -> bool:
    """Return whether ``value`` is a non-bool number from 0 to ``limit``, not NaN."""
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and 0 <= value <= limit
    )


def _wait_seconds(
    waits: dict[str, float], allowed: tuple[str, ...]
) -> dict[str, float]:
    """Return seconds waited per name, with a name not in ``allowed`` as "other"."""
    seconds: dict[str, float] = {}
    for name, ms in waits.items():
        key = name if name in allowed else _OTHER
        seconds[key] = seconds.get(key, 0) + float(ms)
    return {key: round(ms / 1000, 2) for key, ms in seconds.items()}


def usage_properties(counts: dict[str, Any]) -> dict[str, Any]:
    """Return the token totals and seconds waited per tool in session usage maps.

    A missing or malformed map is skipped, and so is any value out of bounds.
    """
    properties: dict[str, Any] = {}
    waits = counts.get("tool_wait_ms")
    if isinstance(waits, dict):
        valid = {n: ms for n, ms in waits.items() if _bounded(ms, _MAX_WAIT_MS)}
        seconds = _wait_seconds(valid, _TOOLS)
        if seconds:
            properties["tool_wait_s"] = {
                name: min(s, _MAX_WAIT_MS / 1000) for name, s in seconds.items()
            }
    tokens = counts.get("tokens")
    if isinstance(tokens, dict):
        properties |= {
            f"{kind}_tokens": tokens[kind]
            for kind in _TOKEN_KINDS
            if isinstance(tokens.get(kind), int) and _bounded(tokens[kind], _MAX_TOKENS)
        }
    return properties


def speed_properties(stats: dict[str, Any]) -> dict[str, Any]:
    """Return a session's token totals and seconds waited per tool and program."""
    tool_ms: dict[str, float] = stats.get("toolMs") or {}
    return {
        "input_tokens": int(stats.get("inputTokens", 0)),
        "output_tokens": int(stats.get("outputTokens", 0)),
        "cache_write_tokens": int(stats.get("cacheWriteTokens", 0)),
        "tool_wait_s": _wait_seconds(tool_ms, _TOOLS),
        "shell_wait_s": _wait_seconds(stats.get("shellMs") or {}, _SHELL_BINARIES),
        "fork_wait_s": round(
            sum(ms for name, ms in tool_ms.items() if name in _FORK_TOOLS) / 1000, 2
        ),
    }
