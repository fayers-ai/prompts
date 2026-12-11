"""Install the cline-hooks Codex hooks, so the turn watcher runs on Codex."""

from __future__ import annotations

from .common.console import log


def try_install_hooks_codex() -> None:
    """Patch Codex hooks.json with cline-hooks entries if available."""
    from .install import _run_tool, user_binary

    binary = user_binary("cline-hook")
    if not binary:
        log("debug", "cline-hook not found on PATH, skipping Codex hook injection.")
        return
    _run_tool([binary, "install", "codex"])


def try_install_codex(*, memory: bool) -> None:
    """Wire Codex to cline-hooks, and to mcp-memory where asked.

    Args:
        memory: Whether to also register mcp-memory.
    """
    from .install import try_install_memory_codex

    try_install_hooks_codex()
    if memory:
        try_install_memory_codex()
