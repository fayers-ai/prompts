"""Tests for retrying a local source fetch that git rejects for credentials."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llm_prompts import cli

if TYPE_CHECKING:
    from pathlib import Path

    from conftest import FakeSubprocess


class TestAuthFailedFetch:
    def test_auth_failed_fetch_is_retried_once_then_names_the_cause(
        self, tmp_path: Path, fake_subprocess: FakeSubprocess
    ) -> None:
        clone = tmp_path / "clone"
        (clone / ".git").mkdir(parents=True)
        fake_subprocess.on(
            "fetch", returncode=128, stderr="fatal: Authentication failed for 'x'"
        )
        fake_subprocess.on("remote", stdout="https://github.com/o/r.git\n")
        fake_subprocess.on("rev-list", "--count", returncode=128)

        outcome = cli._pull_one_local_source("core", str(clone))

        assert not outcome.failed
        assert sum(v.startswith("fetch") for v in fake_subprocess.verbs) == 2
        assert "pull stage" in outcome.messages[0]
        assert "git credentials" in outcome.messages[0]
        assert "gh auth login" in outcome.messages[0]

    def test_auth_failed_fetch_that_works_on_retry_is_not_held(
        self, tmp_path: Path, fake_subprocess: FakeSubprocess
    ) -> None:
        clone = tmp_path / "clone"
        (clone / ".git").mkdir(parents=True)
        fake_subprocess.on(
            "fetch", returncode=[128, 0], stderr=["Authentication failed", ""]
        )
        fake_subprocess.on("rev-list", "--count", stdout="0\n")

        outcome = cli._pull_one_local_source("core", str(clone))

        assert not outcome.failed

    def test_auth_failed_fetch_with_nothing_new_is_skipped_not_held(
        self, tmp_path: Path, fake_subprocess: FakeSubprocess
    ) -> None:
        clone = tmp_path / "clone"
        (clone / ".git").mkdir(parents=True)
        fake_subprocess.on(
            "fetch", returncode=128, stderr="fatal: Authentication failed for 'x'"
        )
        fake_subprocess.on("remote", stdout="https://github.com/o/r.git\n")
        fake_subprocess.on("rev-list", "--count", stdout="0\n")

        outcome = cli._pull_one_local_source("core", str(clone))

        assert not outcome.failed
        assert "gh auth login" in outcome.messages[0]

    def test_local_permission_failure_is_not_retried_or_blamed_on_credentials(
        self, tmp_path: Path, fake_subprocess: FakeSubprocess
    ) -> None:
        clone = tmp_path / "clone"
        (clone / ".git").mkdir(parents=True)
        fake_subprocess.on(
            "fetch",
            returncode=1,
            stderr="error: cannot open .git/FETCH_HEAD: Permission denied",
        )
        fake_subprocess.on("rev-list", "--count", returncode=128)

        outcome = cli._pull_one_local_source("core", str(clone))

        assert outcome.failed == "source_fetch_failed"
        assert sum(v.startswith("fetch") for v in fake_subprocess.verbs) == 1
        assert "credentials" not in outcome.messages[0]

    def test_rejected_credentials_on_another_host_get_no_gh_advice(
        self, tmp_path: Path, fake_subprocess: FakeSubprocess
    ) -> None:
        clone = tmp_path / "clone"
        (clone / ".git").mkdir(parents=True)
        fake_subprocess.on(
            "fetch", returncode=128, stderr="fatal: Authentication failed for 'x'"
        )
        fake_subprocess.on("remote", stdout="https://git.example.com/o/r.git\n")
        fake_subprocess.on("rev-list", "--count", returncode=128)

        outcome = cli._pull_one_local_source("core", str(clone))

        assert "git credentials" in outcome.messages[0]
        assert "gh auth" not in outcome.messages[0]
