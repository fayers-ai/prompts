"""Compare and update the pi version against the pinned one."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shlex
import shutil
import sys
from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.pi import Pi

from llm_prompts import frontends
from llm_prompts.common.colors import paint
from llm_prompts.common.console import log
from llm_prompts.home import tilde
from llm_prompts.install.pi_shadow import nearest_pi_version, repoint_shadowing_pi
from llm_prompts.render.template import _read_text, clear_read_cache
from llm_prompts.tools.repos import repo_url

if TYPE_CHECKING:
    from collections.abc import Iterable


def _pi_package() -> str:
    """Return the npm package name of pi, or "" if its frontend names none."""
    return frontends.get(Pi.name).cli().npm_package or ""


def _version_key(version: str) -> tuple[int, ...]:
    """Return the numeric components of ``version`` for ordering."""
    return tuple(int(part) for part in re.findall(r"\d+", version))


def _pi_package_version(manifest: Path) -> str:
    """Return the version in the pi package.json ``manifest``, or "" if it is not one."""
    if not manifest.is_file():
        return ""
    try:
        package = json.loads(_read_text(manifest))
    except ValueError:
        return ""
    if not isinstance(package, dict):
        return ""
    return (
        str(package.get("version", "")) if package.get("name") == _pi_package() else ""
    )


def _path_pi_version(launcher: Path) -> str:
    """Return the version of the pi at ``launcher``, or "" if unknown.

    An npm install resolves to a file inside its package, whose package.json
    names the version. The managed launcher under the pi agent directory instead
    reads ``current-version``. A pi anywhere else has no known version.
    """
    from llm_prompts.install import _pi_agent_dir, _pi_package_dir

    resolved = launcher.resolve()
    if version := nearest_pi_version(resolved, _pi_package_version):
        return version
    version_file = _pi_agent_dir() / "install" / "current-version"
    managed = resolved.is_relative_to(
        _pi_agent_dir().resolve()
    ) and not resolved.is_relative_to(_pi_package_dir(_pi_package()).resolve())
    return _read_text(version_file).strip() if managed and version_file.exists() else ""


def _running_pi_version() -> str:
    """Return the version of the pi that ``pi`` on PATH runs, or "" if unknown."""
    which = shutil.which(Pi.name)
    return _path_pi_version(Path(which)) if which else ""


def _pinned_pi_install_command(pinned: str) -> list[str]:
    """Return the npm command that installs pi ``pinned`` into the pi agent npm directory.

    Honours the ``npmCommand`` pi setting. Returns an empty list where the
    command is not npm, so a caller falls back to ``pi update --self``.
    """
    from llm_prompts.install import _pi_agent_dir, _settings_path

    settings_path = _settings_path(Pi.name)
    configured = (
        json.loads(_read_text(settings_path)).get("npmCommand")
        if settings_path.exists()
        else None
    )
    base = configured or [shutil.which("npm") or ""]
    if Path(base[0]).name.removesuffix(".cmd").removesuffix(".exe") != "npm":
        return []
    return [
        *base,
        "install",
        "--prefix",
        str((_pi_agent_dir() / "npm").resolve()),
        f"{_pi_package()}@{pinned}",
        "--legacy-peer-deps",
        "--no-audit",
        "--no-fund",
    ]


def _sync_pi_version(sources: Iterable[str]) -> None:
    """Update a pi behind the pinned version, else note how it differs from it.

    A pi in the npm install under the pi agent directory is reinstalled at the
    pinned version. Any other pi runs ``pi update --self``, which installs the
    latest release.

    A symlink launcher on PATH that resolves into a pi package is first
    repointed to the managed pi. The warning below covers every other launcher.

    A version is only reported for the pi that ``pi`` on PATH resolves to. Where
    that is not the npm install under the pi agent directory, a warning names the
    pi that runs and the PATH fix.

    Args:
        sources: Package sources llm-prompts declares.
    """
    from llm_prompts.install import (
        _pi_agent_dir,
        _pi_env,
        _pi_package_dir,
        _run_tool,
        _split_npm_source,
    )

    pinned = next(
        (
            version
            for name, version in map(_split_npm_source, sources)
            if name == _pi_package()
        ),
        "",
    )
    which = shutil.which(Pi.name)
    if not which:
        return
    launcher = Path(which)
    npm_dir = _pi_package_dir(_pi_package())
    npm_version = _pi_package_version(npm_dir / "package.json")
    shadowed = bool(npm_version) and not launcher.resolve().is_relative_to(
        npm_dir.resolve()
    )
    if shadowed and repoint_shadowing_pi(
        launcher,
        npm_dir,
        _pi_agent_dir() / "npm" / "node_modules" / ".bin" / launcher.name,
        _pi_package_version,
    ):
        clear_read_cache()
        shadowed = not launcher.resolve().is_relative_to(npm_dir.resolve())
    if shadowed:
        path_version = _path_pi_version(launcher) or "unknown version"
        wants = f", wants {pinned}" if pinned and pinned != npm_version else ""
        npm_bin = _pi_agent_dir() / "npm" / "node_modules" / ".bin"
        log(
            "warn",
            f"[pi] {tilde(launcher)} ({path_version}) runs instead of the managed pi "
            f"({npm_version}{wants}). Put {tilde(npm_bin)} first on PATH, then rerun "
            "fai-prompts update.",
        )
        return
    installed = _running_pi_version()
    if not pinned or not installed:
        return
    if _version_key(installed) == _version_key(pinned):
        return
    updated_ok = True
    pinned_install: list[str] = []
    if _version_key(installed) < _version_key(pinned):
        pinned_install = (
            _pinned_pi_install_command(pinned)
            if launcher.resolve().is_relative_to(npm_dir.resolve())
            else []
        )
        command = pinned_install or [which, "update", "--self"]
        updated_ok = not _run_tool(command, _pi_env(), progress_on_stderr=True)
        clear_read_cache()
        updated = _running_pi_version() or installed
        if _version_key(updated) == _version_key(pinned):
            log("success", f"[pi] Updated pi from {installed} to {updated}.")
            return
        installed = updated
    if _version_key(installed) < _version_key(pinned):
        outcome = "is still behind" if updated_ok else "is behind"
        failed = "" if updated_ok else " and the update failed"
        retry = shlex.join(pinned_install) if pinned_install else "pi update"
        message = f"pi {installed} {outcome} the tested {pinned}{failed}, run {retry}"
    else:
        message = (
            f"pi {installed} is newer than tested {pinned} - if extensions break, "
            f"report it at {repo_url('llm-prompts')}/issues"
        )
    print(paint(f"[fai-prompts] {message}", "grey"), file=sys.stderr)
