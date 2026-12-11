"""The installed llm-prompts version and its restart."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from typing import TYPE_CHECKING

from llm_prompts.tools.setup import release_version

if TYPE_CHECKING:
    from llm_prompts.common import telemetry

from llm_prompts import cli

from .constants import _UPDATE_RESUME_ENV


def _reexec_update(
    changed_sources: set[str],
    size_baseline: dict[Path, str],
    run: telemetry.Run,
    held: dict[str, list[str]],
) -> None:
    """Restart `update` on the upgraded code, handing over the work done so far."""
    os.environ[_UPDATE_RESUME_ENV] = json.dumps(
        {
            "held": held,
            "changed_sources": sorted(changed_sources),
            "size_baseline": {str(path): h for path, h in size_baseline.items()},
            "telemetry": run.hand_over(),
        }
    )
    sys.stdout.flush()
    sys.stderr.flush()
    os.execvp(sys.argv[0], sys.argv)


def _get_installed_commit(package_name: str) -> str | None:
    """Get the installed commit hash from direct_url.json in a uv tool env."""
    installed = cli._get_installed_dist(package_name)
    return installed[1] if installed else None


def _get_installed_dist(package_name: str) -> tuple[Path, str] | None:
    """Find a tool's git-installed direct_url.json in a uv tool env.

    Returns:
        The direct_url.json path and its commit hash, or None if not found.
    """
    import json

    uv_tools = Path.home() / ".local" / "share" / "uv" / "tools"
    dist_name = package_name.replace("-", "_")

    search_dirs = [uv_tools / package_name, uv_tools / "llm-prompts"]
    for tools_dir in search_dirs:
        if not tools_dir.is_dir():
            continue
        for dist_info in tools_dir.rglob(f"{dist_name}-*.dist-info/direct_url.json"):
            try:
                data = json.loads(dist_info.read_text(encoding="utf-8"))
                vcs_info = data.get("vcs_info", {})
                commit_id: str | None = vcs_info.get("commit_id")
                if commit_id:
                    return dist_info, commit_id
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
