"""Sync pi-permission-system config with the seed and Claude MCP permissions."""

from __future__ import annotations

import json
import os
import re
from typing import TYPE_CHECKING, Any

from fai_core import InstallKind
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode

from llm_prompts import frontends
from llm_prompts.common.console import log
from llm_prompts.common.jsonfile import write_text_atomic
from llm_prompts.home import is_rooted
from llm_prompts.install.permissions import settings_in
from llm_prompts.pi.permission_seed import fix_permission_config
from llm_prompts.render.template import _read_text

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from pathlib import Path


def _dump_json_like(value: Any, original: str) -> str:
    """Return ``value`` as JSON with the indent and final newline of ``original``."""
    indent = re.search(r"^[ \t]+(?=\S)", original, re.MULTILINE)
    dumped = json.dumps(
        value, indent=indent.group() if indent else None, ensure_ascii=False
    )
    return dumped + ("\n" if original.endswith("\n") else "")


_PI_PERMISSION_ACTIONS = (("allow", "allow"), ("ask", "ask"), ("deny", "deny"))


def _claude_mcp_permissions(
    home: Path, read_pi_servers: Callable[[], Iterable[str]]
) -> dict[str, str] | None:
    """Translate Claude's MCP permission rules into pi's ``mcp`` permission rules.

    Claude's settings come from the folder that ``CLAUDE_CONFIG_DIR`` moves, if set.
    Only rules for servers in pi's ``mcp.json`` are used. A server with Claude
    rules but no server-wide allow defaults to ``ask``, ahead of its tool rules.

    Args:
        home: The user's home directory.
        read_pi_servers: Returns the server names in pi's ``mcp.json``.

    Returns:
        Ordered pi rules (last match wins), or None when Claude's settings
        are unparseable.
    """
    claude = frontends.get(ClaudeCode.name)
    claude_dirs = claude.install_dirs(home, {} if is_rooted() else os.environ)
    settings_path = settings_in(claude, claude_dirs[InstallKind.PERMISSIONS])
    if not settings_path.exists():
        return {}
    try:
        permissions = json.loads(_read_text(settings_path)).get("permissions", {})
    except json.JSONDecodeError:
        log("warn", "[pi] Could not parse Claude settings, skipping MCP permissions.")
        return None
    pi_servers = sorted(read_pi_servers(), key=len, reverse=True)
    server_rules: dict[str, str] = {}
    tool_rules: dict[str, str] = {}
    for claude_list, action in _PI_PERMISSION_ACTIONS:
        for rule in permissions.get(claude_list, []):
            server = next(
                (s for s in pi_servers if rule.startswith(f"mcp__{s}__")), None
            )
            if server is None:
                continue
            tool = rule.removeprefix(f"mcp__{server}__")
            if tool == "*":
                server_rules[server] = action
            else:
                tool_rules[f"{server}:{tool}"] = action
    touched = {key.split(":", 1)[0] for key in tool_rules} | set(server_rules)
    defaults = {s: "ask" for s in sorted(touched) if s not in server_rules}
    return {**defaults, **server_rules, **tool_rules}


def _pi_permission_config(agent_dir: Path) -> Path:
    """Return the pi-permission-system config path under ``agent_dir``."""
    return agent_dir / "extensions" / "pi-permission-system" / "config.json"


def _fix_pi_permission_config(
    agent_dir: Path, seed: dict[str, Any], offered: list[str]
) -> list[str]:
    """Apply ``fix_permission_config`` to the user's pi-permission-system config.

    Args:
        agent_dir: Pi's config directory.
        seed: The shipped pi-permission-system config.
        offered: Dotted seed keys offered at earlier installs for this file.

    Returns:
        ``offered`` with each offer recorded.
    """
    config_path = _pi_permission_config(agent_dir)
    try:
        text = _read_text(config_path)
        config = json.loads(text)
    except (FileNotFoundError, json.JSONDecodeError):
        return offered
    if not isinstance(config, dict):
        return offered
    changed, offered = fix_permission_config(config, seed, offered)
    if changed:
        write_text_atomic(config_path, _dump_json_like(config, text))
    return offered


def _sync_pi_mcp_permissions(
    agent_dir: Path, wanted: dict[str, str], previous: list[str]
) -> None:
    """Make pi's ``mcp`` permission rules include exactly the managed ``wanted`` rules.

    Rules the user added themselves are left alone.

    Args:
        agent_dir: Pi's config directory.
        wanted: Rules llm-prompts now declares, in match order.
        previous: Rule keys llm-prompts managed at the last install.
    """
    config_path = _pi_permission_config(agent_dir)
    config: dict[str, Any] = (
        json.loads(_read_text(config_path)) if config_path.exists() else {}
    )
    current: dict[str, str] = config.get("permission", {}).get("mcp", {})
    kept = {k: v for k, v in current.items() if k not in previous and k not in wanted}
    rules = {**kept, **wanted}
    if rules == current and list(rules) == list(current):
        return
    permission = config.setdefault("permission", {})
    if rules:
        permission["mcp"] = rules
    else:
        permission.pop("mcp", None)
    write_text_atomic(config_path, json.dumps(config, indent=2) + "\n")
    log("success", f"[pi] Updated MCP permissions in {config_path}.")
