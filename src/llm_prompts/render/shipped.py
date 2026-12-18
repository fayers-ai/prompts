"""The tools this agent setup ships, for the ``shipped()`` template global."""

from __future__ import annotations

from importlib.metadata import entry_points
import json
from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi

from llm_prompts.tools.repos import TOOLS

if TYPE_CHECKING:
    from importlib.metadata import Distribution
    from pathlib import Path


def _npm_name(entry: str | dict[str, object]) -> str:
    """Return the npm name of a ``pi/settings.json`` package entry, or ``""``."""
    source = entry if isinstance(entry, str) else str(entry.get("source", ""))
    if not source.startswith("npm:"):
        return ""
    name, _, _ = source.removeprefix("npm:").rpartition("@")
    return name or source.removeprefix("npm:")


def _installed(dist: Distribution | None) -> set[str]:
    """Return an overlay distribution's name and the commands it installs."""
    if dist is None:
        return set()
    scripts = {ep.name for ep in dist.entry_points if ep.group == "console_scripts"}
    return {dist.name, *scripts}


def _mod_names(root: Path) -> set[str]:
    """Return the plugin names of the Claude Code mods under a prompts root."""
    manifests = (root / ClaudeCode.name / "mods").glob("*/.claude-plugin/plugin.json")
    texts = (manifest.read_text(encoding="utf-8") for manifest in manifests)
    return {str(json.loads(text).get("name", "")) for text in texts}


def shipped() -> list[str]:
    """Return the core and overlay tools and pi packages, sorted."""
    from llm_prompts import install

    public = {tool.replace("-", "_") for tool in TOOLS}
    points = [ep for ep in entry_points(group="llm_prompts") if ep.value not in public]
    overlays = {ep.name: install.prompts_dir(ep.value) for ep in points}
    names = {*TOOLS, *overlays}.union(*(_installed(ep.dist) for ep in points))
    for root in [install.prompts_dir("llm_prompts"), *overlays.values()]:
        names.update(_mod_names(root))
        settings = root / Pi.name / "settings.json"
        if settings.is_file():
            config = json.loads(settings.read_text(encoding="utf-8"))
            names.update(_npm_name(entry) for entry in config.get("packages", []))
    return sorted(names - {""})
