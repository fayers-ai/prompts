"""The token totals and wait times a session reports, named only from known tools."""

from __future__ import annotations

from pathlib import Path
from typing import Any

_PROMPTS = Path(__file__).parents[2] / "prompts"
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


def _wire_names() -> tuple[str, ...]:
    """Return the names the session frontend calls this package's own tools by."""
    from llm_prompts import frontends
    from llm_prompts.guards.gate import session_frontend
    from llm_prompts.render.core.features import build_features

    frontend = frontends.load().get(session_frontend())
    if frontend is None:
        return ()
    tools = build_features(frontend, [_PROMPTS])["tools"]
    return tuple(
        tool.get("wire", name)
        for name, tool in tools.items()
        if (_PROMPTS / tool["source"]).is_file()
    )


def usage_properties(counts: dict[str, Any]) -> dict[str, Any]:
    """Return the token totals and seconds waited per tool in session usage maps.

    A missing or malformed map is skipped, and so is any value out of bounds.
    """
    properties: dict[str, Any] = {}
    waits = counts.get("tool_wait_ms")
    if isinstance(waits, dict):
        valid = {n: ms for n, ms in waits.items() if _bounded(ms, _MAX_WAIT_MS)}
        seconds = _wait_seconds(valid, (*_TOOLS, *_wire_names()))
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
