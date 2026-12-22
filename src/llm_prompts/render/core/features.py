"""The fai features llm-prompts ships for a frontend, built from the shipped sources."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, NotRequired, TypedDict

from fai_core import FrontendCapability

from llm_prompts import frontends
from llm_prompts.config.settings import configured
from llm_prompts.frontends import source_dir
from llm_prompts.pi.extension_factories import extension_entries
from llm_prompts.render.core.headers import parse_header

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import Path

    from fai_core import Frontend

PLUGIN_FILE = "plugin.json"
PACKAGE_TOOLS_FILE = "package-tools.json"
_GUARDS_SOURCE = "llm_prompts/guards"
_STARTUP_BLOCKS_SOURCE = "llm_prompts/guards/session/startup_blocks.py"


class FaiTool(TypedDict):
    """A tool in a frontend's fai features."""

    source: str
    params: list[str]
    role: NotRequired[str]
    wire: NotRequired[str]


class FaiItem(TypedDict):
    """A command or feature in a frontend's fai features."""

    source: str


class FaiFeatures(TypedDict):
    """One frontend's shipped fai features.

    With ``plugin_on`` false, ``tools``, ``commands`` and ``features`` hold none of
    the plugin's items. The ``guards`` and ``startup-blocks`` features stay.
    """

    plugin_on: bool
    tools: dict[str, FaiTool]
    commands: dict[str, FaiItem]
    features: dict[str, FaiItem]


def _plugin_config(folders: Iterable[Path]) -> dict[str, str]:
    """Read the plugin file of the first folder that has one.

    Args:
        folders: The frontend's source folders, overlays first.

    Returns:
        The plugin file's keys, or none where no folder holds a plugin file.
    """
    for folder in folders:
        plugin = folder / PLUGIN_FILE
        if plugin.is_file():
            config: dict[str, str] = json.loads(plugin.read_text(encoding="utf-8"))
            return config
    return {}


def _entry_files(roots: Sequence[Path], frontend: type[Frontend]) -> dict[str, str]:
    """Find the files whose headers name the shipped tools, commands and features.

    Args:
        roots: Prompt roots, overlays first.
        frontend: The frontend whose source folder is read.

    Returns:
        The header text of each entry file by its path under its root. A file in an
        earlier root replaces the file at the same path under the frontend's folder in
        a later root.
    """
    found: dict[str, tuple[str, str]] = {}
    for root in roots:
        folder = source_dir(root, frontend)
        for path in (
            *extension_entries(folder / "extensions"),
            *sorted(folder.glob("mods/*/hooks/**/*.js")),
        ):
            found.setdefault(
                path.relative_to(folder).as_posix(),
                (path.relative_to(root).as_posix(), path.read_text(encoding="utf-8")),
            )
    return dict(found.values())


def _package_name(entry: object) -> str:
    """Return the npm name of a settings ``packages`` entry, or an empty string."""
    spec = entry.get("source", "") if isinstance(entry, dict) else entry
    if not isinstance(spec, str):
        return ""
    if not spec.startswith("npm:"):
        return ""
    spec = spec.removeprefix("npm:")
    name, _, _ = spec.rpartition("@")
    return name or spec


def _package_tools(folders: Iterable[Path]) -> dict[str, FaiTool]:
    """Find the tools of the packages that settings list, from ``package-tools.json``.

    Args:
        folders: The frontend's source folders, overlays first.

    Returns:
        Each tool by name, with its package as the source.
    """
    listed: set[str] = set()
    known: dict[str, dict[str, Any]] = {}
    for folder in folders:
        settings = folder / "settings.json"
        if settings.is_file():
            config = json.loads(settings.read_text(encoding="utf-8"))
            listed.update(_package_name(entry) for entry in config.get("packages", []))
        package_tools = folder / PACKAGE_TOOLS_FILE
        if package_tools.is_file():
            for package, tools in json.loads(
                package_tools.read_text(encoding="utf-8")
            ).items():
                known.setdefault(package, tools)
    found: dict[str, FaiTool] = {}
    for package in sorted(listed & known.keys()):
        for name, tool in known[package].items():
            entry: FaiTool = {
                "source": package,
                "params": [str(param) for param in tool.get("params", [])],
            }
            if role := tool.get("role"):
                entry["role"] = str(role)
            found.setdefault(name, entry)
    return found


def build_features(frontend: type[Frontend], roots: Sequence[Path]) -> FaiFeatures:
    """Build the fai features llm-prompts ships for a frontend.

    The tools, commands and features are the items of the ``Tools``, ``Commands``,
    ``Features`` and ``Keys`` header lines of the shipped entry files, plus the tools
    that ``package-tools.json`` gives the packages the settings file lists. Each
    ``Keys`` item is a feature named ``key:<key>``. The ``guards`` and
    ``startup-blocks`` features are present where the frontend can stop a tool call,
    whatever the plugin switch says. Each tool's ``wire`` is the name the frontend
    calls it by, through the plugin's ``mcp_server`` where it names one.

    Args:
        frontend: The frontend to build for.
        roots: Prompt roots, overlays first. An entry file in an overlay replaces the
            core file at the same path.

    Returns:
        The frontend's fai features.
    """
    folders = [source_dir(root, frontend) for root in roots]
    plugin = _plugin_config(folders)
    switch = plugin.get("switch")
    features: FaiFeatures = {
        "plugin_on": bool(configured(switch)) if switch else True,
        "tools": {},
        "commands": {},
        "features": {},
    }
    if features["plugin_on"]:
        for source, text in _entry_files(roots, frontend).items():
            header = parse_header(text)
            for tool in header.tools:
                entry: FaiTool = {"source": source, "params": list(tool.params)}
                if tool.role is not None:
                    entry["role"] = tool.role.value
                features["tools"].setdefault(tool.name, entry)
            for command in header.commands:
                features["commands"].setdefault(command, {"source": source})
            for name in (*header.features, *(f"key:{key}" for key in header.keys)):
                features["features"].setdefault(name, {"source": source})
        for name, tool_entry in _package_tools(folders).items():
            features["tools"].setdefault(name, tool_entry)
        server = plugin.get("mcp_server")
        for name, tool_entry in features["tools"].items():
            tool_entry["wire"] = (
                frontend.mcp_tool_name(server, name) if server else name
            )
    if frontend.has(FrontendCapability.TOOL_CALL_GUARDS):
        features["features"]["guards"] = {"source": _GUARDS_SOURCE}
        features["features"]["startup-blocks"] = {"source": _STARTUP_BLOCKS_SOURCE}
    return features


def runtime_features(frontend: type[Frontend]) -> FaiFeatures:
    """Build the fai features of a frontend for a running hook or guard.

    Args:
        frontend: The frontend to build for.

    Returns:
        The features from this package's prompt root and the overlay roots.
    """
    from llm_prompts.guards.push.submission import prompt_roots

    return build_features(frontend, prompt_roots())


def session_features(name: str) -> FaiFeatures:
    """Build the fai features of the frontend called ``name``.

    Args:
        name: The frontend's name.

    Returns:
        The frontend's runtime features, or empty ones where no frontend has the name.
    """
    frontend = frontends.load().get(name)
    if frontend is None:
        return {"plugin_on": False, "tools": {}, "commands": {}, "features": {}}
    return runtime_features(frontend)
