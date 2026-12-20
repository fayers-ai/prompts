"""The installed llm-prompts version and its restart."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from typing import TYPE_CHECKING

from llm_prompts.tools.env.uv_dir import _uv_tools_dir
from llm_prompts.tools.setup import release_version

if TYPE_CHECKING:
    from collections.abc import Iterator

    from llm_prompts.common import telemetry

from llm_prompts import cli

from .constants import _UPDATE_RESUME_ENV


def _reexec_update(
    changed_sources: set[str],
    size_baseline: dict[Path, str],
    run: telemetry.Run,
    held: dict[str, list[str]],
    restart_memory: bool = False,
) -> None:
    """Restart `update` on the upgraded code, handing over the work done so far."""
    os.environ[_UPDATE_RESUME_ENV] = json.dumps(
        {
            "held": held,
            "changed_sources": sorted(changed_sources),
            "restart_memory": restart_memory,
            "size_baseline": {str(path): h for path, h in size_baseline.items()},
            "telemetry": run.hand_over(),
        }
    )
    sys.stdout.flush()
    sys.stderr.flush()
    os.execvp(sys.argv[0], sys.argv)


def _is_runtime_file(rel: str, package_name: str) -> bool:
    """Whether a RECORD path is a file the installed package runs, not its packaged prompts or metadata."""
    parts = Path(rel).parts
    if not parts or Path(rel).is_absolute() or ".." in parts:
        return False
    if parts[0].endswith((".dist-info", ".data")) or "__pycache__" in parts:
        return False
    return parts[:2] != (package_name.replace("-", "_"), "prompts")


def _dist_info_dirs(uv_tools: Path, package_name: str) -> Iterator[Path]:
    """Yield a package's dist-info folders across the uv tool envs that can hold it."""
    dist_name = package_name.replace("-", "_")
    for tools_dir in (uv_tools / package_name, uv_tools / "llm-prompts"):
        if tools_dir.is_dir():
            yield from tools_dir.rglob(f"{dist_name}-*.dist-info")


def _find_dist_info(package_name: str) -> Path | None:
    """Find a non-editable package's dist-info folder in a uv tool env, whatever its source."""
    for dist_info in _dist_info_dirs(_uv_tools_dir(), package_name):
        try:
            data = json.loads(
                (dist_info / "direct_url.json").read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError):
            data = {}
        if data.get("dir_info", {}).get("editable"):
            return None
        return dist_info
    return None


def _server_code_hash(package_name: str) -> str | None:
    """Hash the runtime files of an installed uv tool env package.

    Packaged prompts and dist-info metadata are left out of the hash.

    Returns:
        The hash, or None for an editable install or when the file list cannot be read.
    """
    import csv
    import hashlib

    dist_info = _find_dist_info(package_name)
    if not dist_info:
        return None
    try:
        with (dist_info / "RECORD").open(encoding="utf-8", newline="") as f:
            rels = sorted(row[0] for row in csv.reader(f) if row)
    except OSError:
        return None
    digest = hashlib.sha256()
    count = 0
    for rel in rels:
        if not _is_runtime_file(rel, package_name):
            continue
        try:
            content = (dist_info.parent / rel).read_bytes()
        except OSError:
            return None
        digest.update(rel.encode() + b"\0" + hashlib.sha256(content).digest())
        count += 1
    return digest.hexdigest() if count else None


def _get_installed_commit(package_name: str) -> str | None:
    """Get the installed commit hash from direct_url.json in a uv tool env."""
    installed = cli._get_installed_dist(package_name)
    return installed[1] if installed else None


def _get_installed_dist(package_name: str) -> tuple[Path, str] | None:
    """Find a tool's git-installed direct_url.json in a uv tool env.

    Returns:
        The direct_url.json path and its commit hash, or None if not found.
    """
    for dist_info in _dist_info_dirs(_uv_tools_dir(), package_name):
        direct_url = dist_info / "direct_url.json"
        try:
            data = json.loads(direct_url.read_text(encoding="utf-8"))
            vcs_info = data.get("vcs_info", {})
            commit_id: str | None = vcs_info.get("commit_id")
            if commit_id:
                return direct_url, commit_id
        except (OSError, json.JSONDecodeError):
            continue
    return None


def _get_installed_version(
    package_name: str,
) -> tuple[str | None, str | None, bool]:
    """Get a uv tool env's git-installed commit, its version as a stable vX.Y.Z tag, and whether it was installed at that tag."""
    installed = cli._get_installed_dist(package_name)
    if not installed:
        return None, None, False
    tag = "v" + installed[0].parent.name.removesuffix(".dist-info").rpartition("-")[2]
    if not release_version(tag):
        return installed[1], None, False
    vcs_info = json.loads(installed[0].read_text(encoding="utf-8")).get("vcs_info", {})
    return installed[1], tag, vcs_info.get("requested_revision") == tag
