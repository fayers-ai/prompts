"""Per-repo sync."""

from __future__ import annotations

from .sync_publish import _SyncPublish


class _RepoSync(_SyncPublish):
    """One repo's sync: observe the remote, pull, copy into main, publish, remove merged worktrees."""
