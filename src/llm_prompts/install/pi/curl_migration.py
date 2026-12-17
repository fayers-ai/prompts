"""Remove the pi.dev curl install once the npm pi takes over PATH."""

import json
import os
from pathlib import Path
import subprocess
from typing import Any

from llm_prompts.common.console import log
from llm_prompts.home import user_home
from llm_prompts.render.template import _read_text


def _pi_bin() -> str:
    """Return the pi frontend name, which is also the pi binary name."""
    from cline_hooks.frontends.pi.protocol import PiProtocol

    spec = PiProtocol.frontend_spec
    return spec.name if spec is not None else ""


def _unlink_file(path: Path) -> None:
    """Delete the regular file ``path`` and log it, or report why it stays."""
    if path.is_file() and not path.is_symlink():
        path.unlink()
        log("success", f"[pi] Removed {path}.")
    elif _exists(path):
        log("warn", f"[pi] Left {path} in place, it is not a regular file.")


def _exists(path: Path) -> bool:
    """Return whether ``path`` exists, counting a dangling symlink."""
    return path.is_symlink() or path.exists()


def _curl_install_marker(agent_dir: Path) -> dict[str, Any] | None:
    """Return the pi.dev installer's marker if it owns ``bin/pi`` and ``install``."""
    try:
        marker = json.loads(_read_text(agent_dir / "install" / "managed-install.json"))
        launcher = _read_text(agent_dir / "bin" / _pi_bin())
    except (OSError, ValueError):
        return None
    owned = (
        isinstance(marker, dict)
        and marker.get("kind") == "pi-managed-install"
        and "current-version" in launcher
    )
    return marker if owned else None


def _pi_node_dir() -> Path:
    """Return the Node.js directory the pi.dev installer keeps in the data dir."""
    data_dir = os.environ.get("XDG_DATA_HOME")
    return (
        Path(data_dir) if data_dir else user_home() / ".local" / "share"
    ) / "pi-node"


def _probe_env(env: dict[str, str]) -> dict[str, str]:
    """Return ``env`` without the Node.js directory the curl launcher puts on PATH."""
    env = dict(env)
    pi_node_bin = _pi_node_dir() / "current" / "bin"
    env["PATH"] = os.pathsep.join(
        entry
        for entry in env.get("PATH", "").split(os.pathsep)
        if Path(entry) != pi_node_bin
    )
    return env


def _first_pi_on_path(skipping: Path) -> Path | None:
    """Return the first ``pi`` on PATH that does not resolve to ``skipping``."""
    for directory in filter(None, os.environ.get("PATH", "").split(os.pathsep)):
        candidate = Path(directory) / _pi_bin()
        if (
            candidate.is_file()
            and os.access(candidate, os.X_OK)
            and candidate.resolve() != skipping.resolve()
        ):
            return candidate
    return None


def _remove_curl_files(agent_dir: Path, curl_pi: Path) -> None:
    """Remove the curl installer's files and empty directories from ``agent_dir``."""
    install_dir = agent_dir / "install"
    for path in (
        curl_pi,
        install_dir / "current-version",
        install_dir / "managed-install.json",
    ):
        _unlink_file(path)
    for directory in (install_dir, curl_pi.parent):
        if directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()
            log("success", f"[pi] Removed {directory}.")
    for leftover in (install_dir / "releases", install_dir / "staging"):
        if leftover.exists():
            log("info", f"[pi] Left {leftover} in place. You can remove it.")


def migrate_curl_pi(agent_dir: Path, env: dict[str, str]) -> None:
    """Remove the pi.dev curl install in ``agent_dir`` once the npm pi owns PATH."""
    npm_pi = agent_dir / "npm" / "node_modules" / ".bin" / _pi_bin()
    marker = _curl_install_marker(agent_dir)
    if marker is None or not npm_pi.exists():
        return
    curl_pi = agent_dir / "bin" / _pi_bin()
    if subprocess.run(
        [str(npm_pi), "--version"],
        env=_probe_env(env),
        capture_output=True,
        check=False,
    ).returncode:
        log("warn", f"[pi] {npm_pi} does not run, keeping the curl install.")
        return
    remaining = _first_pi_on_path(curl_pi)
    if remaining is None or remaining.resolve() != npm_pi.resolve():
        return
    entrypoint = marker.get("entrypoint")
    entrypoint_path = entrypoint.get("path") if isinstance(entrypoint, dict) else None
    if isinstance(entrypoint_path, str):
        link = Path(entrypoint_path)
        if link.is_symlink() and link.resolve() == curl_pi.resolve():
            link.unlink()
            log("success", f"[pi] Removed {link}.")
    _remove_curl_files(agent_dir, curl_pi)
    pi_node = _pi_node_dir()
    if pi_node.exists():
        log("info", f"[pi] Left {pi_node} in place. Remove it if nothing else uses it.")
