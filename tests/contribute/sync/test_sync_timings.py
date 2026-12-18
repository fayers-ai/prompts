"""Tests that contribute sync --apply reports how long each pass took."""

from __future__ import annotations

import shutil
import subprocess
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

from llm_prompts.git.worktrees import WorktreeEntry
from llm_prompts.github.contribute import sync_publish
from llm_prompts.github.contribute.sync_publish import _SyncPublish

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.real_io
def test_apply_prints_the_time_of_the_rebase_ci_and_push_passes(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    subprocess.run(
        [shutil.which("git") or "git", "init", "-q", "-b", "main", str(tmp_path)],
        check=True,
    )
    entry = WorktreeEntry("/w", "feat/a", "ci", 7, "OPEN", "")
    sync = _SyncPublish(tmp_path, [entry], True, "me")
    clock = iter([0.0, 1.5, 10.0, 13.25, 20.0, 20.5])

    with (
        patch.object(sync_publish, "_clock", lambda: next(clock)),
        patch.object(sync, "remote", return_value=("origin", False)),
        patch.object(sync, "rebase", return_value="tip2"),
        patch.object(sync, "_push_block", return_value=None),
        patch.object(sync, "_push", return_value=entry),
        patch.object(sync, "_announce_pushed", return_value=None),
    ):
        sync._publish_applied(entry, "tip", None, "feat/a", "push", "new", True)

    assert (
        "feat/a: passes took rebase 1.5s, ci 3.2s, push 0.5s" in capsys.readouterr().out
    )
