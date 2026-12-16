"""Uninstall agents and tear down what install set up."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
from typing import TYPE_CHECKING

from llm_prompts.common import console
from llm_prompts.common.console import log
from llm_prompts.common.jsonfile import write_text_atomic
from llm_prompts.home import user_home
from llm_prompts.install import (
    _get_cline_symlinks,
    _kiro_resources,
    _pi_env,
    _pi_rules_dir,
    _read_text,
    _remove_owned_pi_packages,
    _run_tool,
    _settled_claude_permissions,
    _sync_pi_extensions,
    _sync_pi_mcp_permissions,
    _sync_pi_packages,
    _sync_pi_skills,
    claude_permission_lists,
    memory_tool,
    read_claude_permissions,
    remove_claude_statusline,
    user_binary,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from llm_prompts.render.manifest import AgentManifest, ClaudePermissionState


def _remove_empty_dir(path: Path) -> None:
    """Remove a directory when it exists and holds nothing.

    Args:
        path: Directory to remove.
    """
    if path.is_dir() and not any(path.iterdir()):
        path.rmdir()


def _remove_manifest_files(agent_name: str, files: list[str]) -> None:
    """Remove files that were installed for an agent.

    Args:
        agent_name: Agent whose files to remove.
        files: Installed file paths to remove.
    """
    for filepath in files:
        path = Path(filepath)
        if path.is_symlink() or path.is_file():
            path.unlink()
            log("info", f"[{agent_name}] Removed file: {path.name}")
        elif path.is_dir():
            shutil.rmtree(path)
            log("info", f"[{agent_name}] Removed directory: {path.name}")


def _remove_cline_symlinks() -> None:
    """Remove the Cline rules and workflows directory symlinks older versions created."""
    for dest in _get_cline_symlinks():
        if dest.is_symlink():
            dest.unlink()
            log("info", f"[cline] Removed symlink: {dest}")


def _unpatch_kiro_agent_config(agent_config_path: str) -> None:
    """Remove llm-prompts resource entries from a Kiro agent config.

    Args:
        agent_config_path: Path to the agent JSON file to unpatch.
    """
    config_path = Path(agent_config_path)
    if not config_path.exists():
        return

    config = json.loads(config_path.read_text(encoding="utf-8"))
    existing: list[str] = config.get("resources", [])
    to_remove = set(_kiro_resources())
    filtered = [r for r in existing if r not in to_remove]

    if filtered != existing:
        config["resources"] = filtered
        config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        removed = len(existing) - len(filtered)
        log("success", f"Removed {removed} resource(s) from {config_path}.")


def _disallow_update_claude_code() -> None:
    """Remove Bash(fai-prompts update *) from Claude Code permissions.allow."""
    settings_path = user_home() / ".claude" / "settings.json"
    if not settings_path.exists():
        return
    settings = read_claude_permissions(settings_path, ["allow"])
    if settings is None:
        return
    allow = settings["permissions"].get("allow", [])
    rule = "Bash(fai-prompts update *)"
    if rule in allow:
        allow.remove(rule)
        settings_path.write_text(
            json.dumps(settings, indent=2) + "\n", encoding="utf-8"
        )
        log(
            "success",
            "Removed Bash(fai-prompts update *) from Claude Code permissions.",
        )


def _remove_claude_permissions(
    states: dict[str, ClaudePermissionState] | None,
) -> dict[str, ClaudePermissionState]:
    """Remove the permission rules llm-prompts added from each Claude Code settings file.

    A file that is now a symlink, sits behind one, or cannot be read, parsed or
    written is left alone.

    Args:
        states: Rules the manifest records, by resolved settings path.

    Returns:
        The records of the files that could not be cleaned, to retry later.
    """
    failed: dict[str, ClaudePermissionState] = {}
    for path_text, state in (states or {}).items():
        settings_path = Path(path_text)
        if not settings_path.exists() and not settings_path.is_symlink():
            continue
        if settings_path.resolve() != settings_path or not settings_path.is_file():
            log(
                "warn",
                f"{settings_path} is no longer a plain file, keeping default permissions.",
            )
            failed[path_text] = state
            continue
        try:
            text = _read_text(settings_path)
            settings = json.loads(text)
            permissions = claude_permission_lists(settings, list(state["owned"]))
            if permissions is None:
                log("warn", f"Unexpected shape in {settings_path}. Keeping its record.")
                failed[path_text] = state
                continue
            owned = _settled_claude_permissions(state, text)
            removed = False
            for name, rules in owned.items():
                kept = [r for r in permissions.get(name, []) if r not in rules]
                if len(kept) != len(permissions.get(name, [])):
                    permissions[name] = kept
                    removed = True
            if removed:
                write_text_atomic(settings_path, json.dumps(settings, indent=2) + "\n")
                log("success", f"Removed default permissions from {settings_path}.")
        except (OSError, json.JSONDecodeError) as error:
            log(
                "warn", f"Could not clean {settings_path}: {error}. Keeping its record."
            )
            failed[path_text] = state
    return failed


_HOOK_AGENTS = ("claude-code", "antigravity", "opencode", "pi")
_MEMORY_TEARDOWN_OPTIONS = ("--agent", "--keep-service")


def _hooks_tool() -> str:
    """Return the hooks command a teardown runs: `fai-hooks`, or the old `cline-hook` of an older install."""
    return "fai-hooks" if user_binary("fai-hooks") else "cline-hook"


def _run_teardown(
    tool: str,
    subcommand: list[str],
    args: Sequence[str] = (),
    *,
    needs: tuple[str, ...] = (),
    env: dict[str, str] | None = None,
) -> bool:
    """Run a companion tool's teardown command where its user-wide install has it.

    Args:
        tool: The companion tool's executable name.
        subcommand: The teardown subcommand words.
        args: Arguments passed after the subcommand.
        needs: Options the subcommand's help must list for it to run.
        env: Environment for the command, or None to inherit.

    Returns:
        Whether the command ran and succeeded.
    """
    binary = user_binary(tool)
    if not binary:
        return False
    probe = subprocess.run(
        [binary, *subcommand, "--help"], check=False, capture_output=True, text=True
    )
    retry = f"Update {tool}, then run `{shlex.join([tool, *subcommand, *args])}`."
    if probe.returncode:
        log(
            "warn",
            f"{tool} has no `{shlex.join(subcommand)}` command, skipped it. {retry}",
        )
        return False
    missing = [
        option
        for option in needs
        if not re.search(rf"(?<![\w-]){re.escape(option)}(?![\w-])", probe.stdout)
    ]
    if missing:
        log(
            "warn",
            f"{tool} {shlex.join(subcommand)} lacks {', '.join(missing)}, skipped it."
            f" {retry}",
        )
        return False
    returncode = _run_tool([binary, *subcommand, *args], env=env)
    if returncode:
        log(
            "error",
            f"`{tool} {shlex.join(subcommand)}` failed with exit code {returncode}.",
        )
    return not returncode


def _teardown_memory(remaining: Mapping[str, AgentManifest]) -> None:
    """Remove the memory setup of the agents and Kiro configs no longer installed."""
    from llm_prompts.render.manifest import read_memory_record, write_memory_record

    record = read_memory_record()
    kept_configs = {
        e["agent_config"] for e in remaining.values() if "agent_config" in e
    } & set(record["kiro_agent_configs"])
    configs = sorted(set(record["kiro_agent_configs"]) - kept_configs)
    agents = sorted(set(record["agents"]) - set(remaining) - {"kiro"})
    agents += ["kiro"] if configs else []
    if not agents:
        return
    kept_agents = set(record["agents"]) - set(agents) - {"kiro"}
    kept_agents |= {"kiro"} if kept_configs else set()
    remove_service = record["service_created"] and not kept_agents
    args = [
        *(word for agent in agents for word in ("--agent", agent)),
        *(word for config in configs for word in ("--kiro-agent-config", config)),
        *([] if remove_service else ["--keep-service"]),
    ]
    if _run_teardown(memory_tool(), ["teardown"], args, needs=_MEMORY_TEARDOWN_OPTIONS):
        write_memory_record(
            {
                "agents": sorted(kept_agents),
                "kiro_agent_configs": sorted(kept_configs),
                "service_created": record["service_created"] and not remove_service,
            }
        )


def uninstall(agent_names: list[str] | None = None, *, verbose: bool = False) -> None:
    """Reverse an installation, removing installed files and manifest entries.

    Args:
        agent_names: Agents to uninstall. None means all installed agents.
        verbose: Show debug-level output.
    """
    console._verbose = verbose
    from llm_prompts.render.manifest import (
        delete_agent,
        delete_rendered_rules,
        read_manifest,
    )

    manifest = read_manifest()
    targets = agent_names or list(manifest)
    kept = {
        path
        for name, entry in manifest.items()
        if name not in targets
        for path in entry.get("files", [])
    }
    for name in targets:
        entry = manifest.get(name)
        if entry is None:
            log("warn", f"[{name}] not installed; nothing to remove.")
            continue
        _remove_manifest_files(
            name, [path for path in entry.get("files", []) if path not in kept]
        )
        delete_rendered_rules(name)
        if name == "cline":
            _remove_cline_symlinks()
        if name in _HOOK_AGENTS:
            _run_teardown(
                _hooks_tool(),
                ["uninstall", name],
                env=_pi_env() if name == "pi" else None,
            )
        agent_config = entry.get("agent_config")
        if agent_config:
            _unpatch_kiro_agent_config(agent_config)
            _run_teardown(_hooks_tool(), ["uninstall", "kiro"], [agent_config])
        if name == "claude-code":
            unclean = _remove_claude_permissions(entry.get("claude_permissions"))
            settings_link = user_home() / ".claude" / "settings.json"
            if not {str(settings_link), str(settings_link.resolve())} & set(unclean):
                _disallow_update_claude_code()
                remove_claude_statusline()
        if name == "pi":
            _remove_empty_dir(_pi_rules_dir())
            owned = set(entry.get("pi_installed_packages", []))
            for package in sorted(_remove_owned_pi_packages(owned, set())):
                log(
                    "warn", f"[pi] Run `pi remove npm:{package}` to finish removing it."
                )
            _sync_pi_packages({}, entry.get("packages", []))
            _sync_pi_skills([], entry.get("skills", []))
            _sync_pi_extensions([], entry.get("pi_extensions", []), [])
            _sync_pi_mcp_permissions({}, entry.get("mcp_permissions", []))
        delete_agent(
            name, claude_permissions=unclean if name == "claude-code" else None
        )
        if name == "claude-code" and unclean:
            log("warn", "[claude-code] Fix the settings file, then uninstall again.")
        log("success", f"[{name}] Uninstalled.")
    _teardown_memory(read_manifest())
