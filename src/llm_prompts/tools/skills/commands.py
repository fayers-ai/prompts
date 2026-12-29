"""Skills that a ``[[plugins]]`` entry's ``command`` prints with ``--skill``."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
from typing import Any

from fai_core.definitions.host.multiplexers.herdr import HerdrApp
from fai_core.definitions.signal.notifiers.herdr import Herdr

from llm_prompts import home
from llm_prompts.common.cli.display_name import display_name
from llm_prompts.config.file import config_problem
from llm_prompts.tools.plugins import (
    _SKILL_FILE,
    _SKILLS_DIR,
    _load_plugins,
    _stringify_override,
)

_SKILL_TIMEOUT = 10
_LINKED_MARKER = ".linked"
_DETECTED = {
    Herdr.name: "Control Herdr panes, tabs and agents with the herdr CLI.",
    "hc": (
        "Run and control persistent herdr-core terminals with hc."
        " Use inside Herdr app (HC_TERMINAL_ID set)."
    ),
    HerdrApp.name: "Arrange Herdr app windows, spaces, tabs and panes with herdr-app.",
}


def command_skills_dir() -> Path:
    """Return the directory that holds the generated skills."""
    return home.config_dir() / "command-skills"


def detected_commands(plugins: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return a plugin per known skill command on PATH that ``plugins`` lacks.

    The old ``herdr`` CLI is skipped where ``hc`` is on PATH.
    """
    taken = {str(plugin.get(key)) for plugin in plugins for key in ("name", "command")}
    found = [command for command in _DETECTED if shutil.which(command)]
    if "hc" in found:
        found = [command for command in found if command != Herdr.name]
    return [
        {"name": command, "command": command}
        for command in found
        if command not in taken
    ]


def _linked_marker(plugin: dict[str, Any]) -> Path:
    return command_skills_dir() / str(plugin["name"]) / _LINKED_MARKER


def ensure_generated(plugin: dict[str, Any]) -> Path | None:
    """Write a command plugin's skill, rerunning ``--skill`` only on a change.

    Args:
        plugin: A ``[[plugins]]`` entry with ``name``, ``command``, optional
            ``description`` and ``frontmatter_overrides``.

    Returns:
        The directory holding ``skills/<name>/SKILL.md``, or ``None`` when no
        skill could be written (non-fatal, like ``ensure_cloned``).
    """
    from llm_prompts.common.console import log
    from llm_prompts.install import _apply_frontmatter_overrides

    name, command = str(plugin["name"]), str(plugin["command"])
    root = command_skills_dir() / name
    skill, stamp_file = root / _SKILLS_DIR / name / _SKILL_FILE, root / ".stamp"
    overrides = {
        key: _stringify_override(value)
        for key, value in (plugin.get("frontmatter_overrides") or {})
        .get(name, {})
        .items()
    }
    found = shutil.which(command)
    if not found:
        log("warn", f"[{display_name(name)}] `{command}` is not on PATH")
        return root if skill.is_file() else None
    resolved = Path(found).resolve()
    binary = resolved.stat()
    description = plugin.get("description") or _DETECTED.get(
        command, f"Use the {command} CLI."
    )
    stamp = json.dumps(
        [str(resolved), binary.st_mtime_ns, binary.st_size, overrides, description]
    )
    if skill.is_file() and stamp_file.is_file() and stamp_file.read_text() == stamp:
        return root
    try:
        text = subprocess.run(
            [found, "--skill"],
            capture_output=True,
            text=True,
            check=True,
            timeout=_SKILL_TIMEOUT,
        ).stdout
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError) as e:
        log("warn", f"[{display_name(name)}] `{command} --skill` failed: {e}")
        return root if skill.is_file() else None
    if not text.startswith("---"):
        text = (
            f"---\nname: {name}\ndescription: {json.dumps(description)}\n---\n\n{text}"
        )
    skill.parent.mkdir(parents=True, exist_ok=True)
    skill.write_text(_apply_frontmatter_overrides(text, overrides), encoding="utf-8")
    stamp_file.write_text(stamp)
    return root


def refresh_command_skills(plugins: list[dict[str, Any]] | None = None) -> bool:
    """Regenerate each command skill whose binary changed, and install new ones.

    Failures are logged and never raised, so a session start can call this.
    A broken config file is a failure, as an install would use the default settings.

    Returns:
        True when a new skill was installed.
    """
    from llm_prompts.common.console import log
    from llm_prompts.install import main as install_main
    from llm_prompts.render.manifest import read_manifest

    if problem := config_problem():
        log("warn", f"command skill refresh failed: {problem}")
        return False
    try:
        configured = _load_plugins() if plugins is None else plugins
        fresh = [
            marker
            for plugin in [*configured, *detected_commands(configured)]
            if "command" in plugin
            and ensure_generated(plugin) is not None
            and not (marker := _linked_marker(plugin)).exists()
        ]
        if fresh:
            install_main(list(read_manifest()))
            for marker in fresh:
                marker.touch()
    except (Exception, SystemExit) as e:
        log("warn", f"command skill refresh failed: {e}")
        return False
    return bool(fresh)
