import os
from pathlib import Path
import time

import pytest

from llm_prompts.benchmark import paths

pytestmark = pytest.mark.platform_specific


def test_work_dir_avoids_a_ram_filesystem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mounts = tmp_path / "mounts"
    mounts.write_text(f"tmpfs {tmp_path / 'ram'} tmpfs rw 0 0\n")
    (tmp_path / "ram").mkdir()
    (tmp_path / "disk").mkdir()
    monkeypatch.setattr(paths, "MOUNT_TABLE", mounts)

    monkeypatch.setenv("TMPDIR", str(tmp_path / "ram"))
    assert paths.work_dir() == paths.cache_dir() / "cells"

    monkeypatch.setenv("TMPDIR", str(tmp_path / "disk"))
    assert paths.work_dir() == tmp_path / "disk" / paths.WORK_DIR_NAME


def test_create_run_dir_raises_when_the_runs_path_is_a_broken_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "runs").symlink_to(tmp_path / "missing")
    monkeypatch.setattr(paths, "runs_dir", lambda: tmp_path / "runs")

    with pytest.raises(FileExistsError):
        paths.create_run_dir()


def test_prune_runs_removes_only_old_runs_and_keeps_the_current_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(paths, "runs_dir", lambda: tmp_path / "runs")
    old, fresh, current = (tmp_path / "runs" / n for n in ("old", "fresh", "current"))
    for run in (old, fresh, current):
        run.mkdir(parents=True)
    aged = time.time() - (paths.RUN_KEEP_DAYS + 1) * 86400
    os.utime(old, (aged, aged))
    os.utime(current, (aged, aged))

    paths.prune_runs(keep=current)

    assert [p.name for p in sorted((tmp_path / "runs").iterdir())] == [
        "current",
        "fresh",
    ]


def test_disk_usage_sums_run_and_variant_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(paths, "runs_dir", lambda: tmp_path / "runs")
    monkeypatch.setattr(paths, "variants_dir", lambda: tmp_path / "variants")
    (tmp_path / "runs" / "a").mkdir(parents=True)
    (tmp_path / "runs" / "a" / "f").write_bytes(b"xx")
    (tmp_path / "variants").mkdir()
    (tmp_path / "variants" / "g").write_bytes(b"yyy")

    assert paths.disk_usage() == 5
