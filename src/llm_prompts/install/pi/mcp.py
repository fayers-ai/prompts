"""Read pi's and Claude's MCP server entries and translate them for pi."""

import json
from pathlib import Path
import shutil
from typing import Any

from llm_prompts.common.console import log
from llm_prompts.render.template import _read_text

_PI_MCP_KEYS = ("type", "command", "args", "env", "cwd", "url", "headers")


def _read_mcp_servers(path: Path, label: str) -> dict[str, Any]:
    """Read the ``mcpServers`` map from a JSON file, warning on a bad file.

    Args:
        path: The JSON file.
        label: Name of the file in the warning.

    Returns:
        The servers, empty when the file is missing or unparsable.
    """
    if not path.exists():
        return {}
    try:
        servers: dict[str, Any] = json.loads(_read_text(path)).get("mcpServers", {})
    except json.JSONDecodeError:
        log("warn", f"[pi] Could not parse {label}, skipping MCP servers.")
        return {}
    return servers


def _pi_mcp_wrapper(fragments: list[Path]) -> list[str]:
    """Collect the command words declared by every ``pi/mcp-stdio-wrapper.json``.

    Args:
        fragments: Candidate fragment paths, core first, then overlays.

    Returns:
        Words that prefix a stdio server's command; the last fragment wins, and
        none is declared by default. A fragment that is unparsable, or not a
        non-empty list of strings, declares none and logs a warning.
    """
    wrapper: list[str] = []
    for fragment in fragments:
        if not fragment.is_file():
            continue
        try:
            words = json.loads(_read_text(fragment))
        except json.JSONDecodeError:
            words = None
        valid = (
            isinstance(words, list)
            and bool(words)
            and all(isinstance(word, str) for word in words)
        )
        if not valid:
            log(
                "warn",
                f"[pi] {fragment.name} is not a JSON list of command words, "
                "leaving MCP servers unwrapped.",
            )
        wrapper = words if valid else []
    return wrapper


def _wrapped_stdio_server(entry: dict[str, Any], wrapper: list[str]) -> dict[str, Any]:
    """Return the entry run through the wrapper.

    The entry is unchanged when it is remote, already wrapped (same executable
    and argument prefix) or the wrapper is missing.
    """
    command = entry.get("command")
    args = entry.get("args", [])
    if (
        not wrapper
        or not command
        or (
            Path(command).name == Path(wrapper[0]).name
            and args[: len(wrapper) - 1] == wrapper[1:]
        )
        or not shutil.which(wrapper[0])
    ):
        return entry
    return {**entry, "command": wrapper[0], "args": [*wrapper[1:], command, *args]}


def _pi_mcp_entry(entry: dict[str, Any], wrapper: list[str]) -> dict[str, Any] | None:
    """Return the pi entry for a Claude server, or None where pi cannot run it."""
    if entry.get("type") == "sse" or not (entry.get("command") or entry.get("url")):
        return None
    return _wrapped_stdio_server(
        {k: entry[k] for k in _PI_MCP_KEYS if k in entry}, wrapper
    )
