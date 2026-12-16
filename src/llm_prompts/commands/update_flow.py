"""Collect update messages and reconfigure agents."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from typing import TYPE_CHECKING, Any

from llm_prompts.install import memory_binary
from llm_prompts.tools.setup import (
    _CHANGELOG_PREFIX,
    _UPDATE_INSTRUCTION,
    _uv_tools_dir,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from llm_prompts.render.manifest import AgentManifest

from llm_prompts import cli

from .constants import _MEMORY_FLUSH_TIMEOUT_SECONDS, _MEMORY_TOOL
from .update_messages import (
    _GIT_SOURCE_NOTE,
    _previous_failures_or,
    _previous_source_messages,
    _source_identity,
    _update_check_or_failure,
)

UpdateSources = tuple[list[dict[str, Any]], list[dict[str, Any]]]


def _update_sources() -> UpdateSources:
    """Return the configured tools and plugins, or none without a config file."""
    from llm_prompts.tools.plugins import _load_plugins
    from llm_prompts.tools.setup import _load_config, config_path, read_config

    if not config_path().exists():
        return [], []
    config = read_config()
    return _load_config(config), [
        p for p in _load_plugins(config) if "command" not in p
    ]


def _collect_update_messages(
    previous: tuple[str, list[str]] | None = None,
    sources: UpdateSources | None = None,
) -> list[str]:
    """Collect update-availability messages across all configured tool sources.

    Args:
        previous: The fingerprint and messages of the previous check, to rebuild
            the messages from the refs already fetched instead of fetching.
        sources: The configured tools and plugins, read from config when omitted.

    Returns:
        Message lines describing available updates, in config order, followed
        by a single instruction line when any update is reported.
    """
    from functools import partial

    from llm_prompts.tools.plugins import plugin_source_messages
    from llm_prompts.tools.setup import _is_local_path, _run_parallel_ordered

    tools, plugins = sources or _update_sources()
    checks: list[Callable[[], list[str]]] = []
    for tool in tools:
        name = str(tool.get("name", ""))
        source = str(tool.get("source", ""))
        if _is_local_path(source):
            checks.append(partial(cli._waiting_conflict_messages, name, source))
            check = partial(
                _previous_failures_or,
                _source_identity(tool),
                previous,
                partial(
                    cli._local_source_messages,
                    name,
                    source,
                    str(tool.get("ref", "")),
                    previous is None,
                ),
            )
        elif previous is not None:
            check = partial(
                _previous_source_messages, _source_identity(tool), *previous
            )
        else:
            check = partial(cli._remote_source_messages, name, source)
        checks.append(partial(_update_check_or_failure, _source_identity(tool), check))
    for plugin in plugins:
        name = str(plugin.get("name", ""))
        check = partial(
            _previous_failures_or,
            _source_identity(plugin, "plugin"),
            previous,
            partial(plugin_source_messages, plugin, previous is None),
        )
        checks.append(
            partial(_update_check_or_failure, _source_identity(plugin, "plugin"), check)
        )

    messages: list[str] = []
    for result in _run_parallel_ordered(checks):
        messages.extend(result)
    if any(not m.endswith(f"] {_GIT_SOURCE_NOTE}") for m in messages):
        messages.append(_UPDATE_INSTRUCTION)
    return list(dict.fromkeys(messages))


def _installed_fingerprint(sources: UpdateSources | None = None) -> str:
    """Return each source's identity and installed commit, as JSON, or nothing without sources.

    Args:
        sources: The configured tools and plugins, read from config when omitted.
    """
    from llm_prompts.git.main_sync import run_git
    from llm_prompts.tools.plugins import _checkout_dir
    from llm_prompts.tools.setup import _expand, _is_local_path

    tools, plugins = sources or _update_sources()
    versions: list[list[str]] = []
    for tool in tools:
        name = str(tool.get("name", ""))
        source = str(tool.get("source", ""))
        if _is_local_path(source):
            sha = run_git(_expand(source), "rev-parse", "HEAD").stdout.strip()
        else:
            sha = cli._get_installed_commit(name) or ""
        versions.append([*_source_identity(tool), sha])
    for plugin in plugins:
        checkout = _checkout_dir(str(plugin.get("name", "")))
        sha = run_git(checkout, "rev-parse", "HEAD").stdout.strip()
        versions.append([*_source_identity(plugin, "plugin"), sha])
    return json.dumps(versions) if versions else ""


def _check_for_updates() -> bool:
    """Check configured tool sources for available upstream changes.

    Returns:
        True if any updates are available.
    """
    messages = cli._collect_update_messages()
    for message in messages:
        print(message)
    if not messages:
        print("All tools are up to date.")
    return bool(messages)


def _print_update_status() -> None:
    """Print which sources have updates, ahead of applying them, each release as its changelog link."""
    from llm_prompts.hooks.reinstall import _shorten_for_user

    print("Checking for updates...", flush=True)
    try:
        messages = [
            _shorten_for_user(m) if f"\n{_CHANGELOG_PREFIX}" in m else m
            for m in cli._collect_update_messages()
            if m != _UPDATE_INSTRUCTION
        ]
    except Exception as error:
        messages = [f"[status unavailable: {error}]"]
    print("\n".join(messages) if messages else "No updates found.", flush=True)


def _auto_migrate_memory_db(source: Sequence[str] = ()) -> dict[str, list[str]]:
    """Consolidate a split mcp-memory database, or the one at ``--source``, onto the default path.

    TODO(remove later): transitional self-heal for machines whose service was set up with a
    custom --db-path, which the hook plugin does not inherit (it reads the default). Idempotent
    - a no-op once the DB is already at the default. Remove once all machines are migrated.

    Returns:
        The held entry of mcp-memory where moving the database failed, else none.
    """
    if binary := memory_binary():
        result = subprocess.run(
            [binary, "utils", "migrate-db", *source],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode == cli._ARGPARSE_USAGE_ERROR and not source:
            result = subprocess.run([binary, "migrate-db"], check=False, text=True)
        else:
            print(result.stdout, end="")
            print(result.stderr, end="", file=sys.stderr)
        return {_MEMORY_TOOL: ["memory_move_failed"] * 2} if result.returncode else {}
    return {}


def _reconfigure_agents(
    manifest: dict[str, AgentManifest], *, memory_changed: bool
) -> None:
    """Re-apply hook, memory and agent-config wiring for every installed agent.

    Args:
        manifest: The installed-agent manifest.
        memory_changed: Whether the mcp-memory source moved, gating the memory wiring.
    """
    from llm_prompts.codex_hooks import try_install_codex
    from llm_prompts.install import (
        patch_kiro_agent_config,
        try_allow_update_claude_code,
        try_install_hooks,
        try_install_hooks_antigravity,
        try_install_hooks_claude_code,
        try_install_hooks_opencode,
        try_install_memory,
        try_install_memory_antigravity,
        try_install_memory_claude_code,
        try_install_memory_opencode,
        try_install_memory_pi,
    )

    if "claude-code" in manifest:
        try_install_hooks_claude_code()
        if memory_changed:
            try_install_memory_claude_code()
        try_allow_update_claude_code()

    if "codex" in manifest:
        try_install_codex(memory=memory_changed)

    if "antigravity" in manifest:
        try_install_hooks_antigravity()
        if memory_changed:
            try_install_memory_antigravity()

    if "opencode" in manifest:
        try_install_hooks_opencode()
        if memory_changed:
            try_install_memory_opencode()

    if "pi" in manifest and memory_changed:
        try_install_memory_pi()

    for entry in manifest.values():
        agent_config = entry.get("agent_config")
        if agent_config:
            patch_kiro_agent_config(agent_config)
            try_install_hooks(agent_config)
            if memory_changed:
                try_install_memory(agent_config)


def _standalone_tool_envs() -> set[str]:
    """Return the tracked tools that still have a uv tool env of their own.

    Setup removes these once the tools share one env, which moves their
    binaries and leaves agent hooks and memory servers pointing at nothing.
    """
    return {
        name
        for name in cli._RUN_SETUP_TRACKED_TOOLS
        if (_uv_tools_dir() / name).is_dir()
    }


def _flush_memory_telemetry() -> None:
    """Ask the running mcp-memory server to send its pending usage telemetry."""
    if binary := shutil.which("fai-memory") or shutil.which("mcp-memory"):
        try:
            result = subprocess.run(
                [binary, "utils", "telemetry-flush"],
                check=False,
                capture_output=True,
                text=True,
                timeout=_MEMORY_FLUSH_TIMEOUT_SECONDS,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            print(f"Could not flush mcp-memory telemetry: {error}", file=sys.stderr)
        else:
            if result.returncode not in (0, cli._ARGPARSE_USAGE_ERROR):
                print(
                    f"Could not flush mcp-memory telemetry: exit {result.returncode}",
                    result.stderr.strip(),
                    file=sys.stderr,
                )
