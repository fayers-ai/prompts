"""Tests for waiting on the update lock."""

from __future__ import annotations

import argparse
import fcntl
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from llm_prompts.cli import _changes_installed_versions
from llm_prompts.hooks.reinstall import AutoReinstallPlugin
from llm_prompts.tools import auto_update

if TYPE_CHECKING:
    from conftest import FakeSubprocess

pytestmark = pytest.mark.platform_specific


@pytest.fixture
def state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(auto_update, "state_dir", lambda: tmp_path)
    return tmp_path


def test_a_lock_waits_for_the_holder_to_finish(
    state: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    holder = (state / "auto-update.lock").open("a")
    fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
    monkeypatch.setattr(auto_update, "_sleep", lambda _: holder.close())
    with auto_update.lock(wait=5) as held:
        assert held


def test_a_lock_gives_up_once_the_wait_ends(
    state: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with (state / "auto-update.lock").open("a") as holder:
        fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with auto_update.lock(wait=0.05) as held:
            assert not held


def test_contribute_sync_apply_takes_the_update_lock() -> None:
    args = argparse.Namespace(
        command="contribute", contribute_command="sync", apply=True, only=None
    )
    assert _changes_installed_versions(args)


def test_a_branch_sync_takes_the_update_lock_only_while_it_edits_main() -> None:
    args = argparse.Namespace(
        command="contribute", contribute_command="sync", apply=True, only="feat/a"
    )
    assert not _changes_installed_versions(args)


def test_the_reinstall_hook_does_not_wait_for_the_lock(
    fake_subprocess: FakeSubprocess,
) -> None:
    fake_subprocess.on("llm-prompts", "update")
    AutoReinstallPlugin()._run_update([Path("x.md")])
    env = fake_subprocess.calls[-1][1]["env"]
    assert env[auto_update.LOCK_WAIT_ENV] == "0"


def test_the_lock_wait_comes_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(auto_update.LOCK_WAIT_ENV, "0")
    assert auto_update.lock_wait() == 0


def test_a_run_checks_the_failure_blocker_at_the_fingerprint_after_the_wait(
    state: Path, monkeypatch: pytest.MonkeyPatch, fake_subprocess: FakeSubprocess
) -> None:
    seen: list[str] = []
    monkeypatch.setattr(auto_update, "_fingerprint", lambda: "after-wait")

    def blocker(fingerprint: str) -> str:
        seen.append(fingerprint)
        return "off"

    monkeypatch.setattr(auto_update, "blocker", blocker)
    auto_update.run()
    assert seen == ["after-wait"]


@pytest.mark.parametrize("value", ["soon", "nan", "inf", "-5", ""])
def test_a_bad_lock_wait_falls_back_to_the_default(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv(auto_update.LOCK_WAIT_ENV, value)
    assert auto_update.lock_wait() == auto_update.LOCK_WAIT_SECONDS
