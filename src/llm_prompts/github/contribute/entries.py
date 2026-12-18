"""Worktree entry helpers."""

from __future__ import annotations

from collections.abc import Sequence
import json
from pathlib import Path
import shutil
import subprocess

from fai_core.definitions.signal.notifiers.herdr import Herdr

from ...git.worktrees import Link, WorktreeEntry
from .. import api as github_api
from .commands import _git
from .record import _find


def _remove_worktree(repo: Path, path: Path) -> None:
    """Remove the worktree at ``path`` through Herdr when it has a workspace there, else through git."""
    if shutil.which(Herdr.name):
        listing = subprocess.run(
            [Herdr.name, "worktree", "list", "--cwd", str(repo)],
            capture_output=True,
            text=True,
            check=False,
        )
        try:
            found = json.loads(listing.stdout)["result"]["worktrees"]
        except (ValueError, KeyError):
            found = []
        workspace = next(
            (w.get("open_workspace_id") for w in found if Path(w["path"]) == path), None
        )
        if (
            workspace
            and subprocess.run(
                [Herdr.name, "worktree", "remove", "--workspace", workspace],
                capture_output=True,
                check=False,
            ).returncode
            == 0
        ):
            return
    _git("worktree", "remove", str(path), repo=repo)


def _with_ref(link: Link, dependency: WorktreeEntry | None) -> Link:
    """Return ``link`` with the ``owner/repo#N`` of its dependency's PR once there is one; a ref never changes."""
    if link.ref or dependency is None or dependency.pr is None:
        return link
    owner, name = github_api.base_repo(Path(dependency.repo))
    return link._replace(ref=f"{owner}/{name}#{dependency.pr}")


def _cached_refs(entries: Sequence[WorktreeEntry]) -> list[WorktreeEntry]:
    """Return ``entries`` with every link's ref filled in where its dependency has a PR."""
    return [
        e._replace(
            depends_on=tuple(
                _with_ref(link, _find(entries, link.repo, link.branch))
                for link in e.depends_on
            )
        )
        for e in entries
    ]
