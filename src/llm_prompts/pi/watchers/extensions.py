"""The extensions a watcher's child process loads."""

from __future__ import annotations


def watcher_extensions(configured: list[str]) -> list[str] | None:
    """Return the extension paths a tool watcher's child loads.

    A child runs without discovered extensions, so it only finds a model
    provider if an extension that registers it is loaded.

    Args:
        configured: The ``watcher.extensions`` setting.

    Returns:
        The setting when it has entries, else every installed extension that
        registers a model provider, else ``None``.
    """
    if configured:
        return configured
    from llm_prompts.install import _pi_agent_dir, pi_provider_extensions

    return pi_provider_extensions(_pi_agent_dir()) or None
