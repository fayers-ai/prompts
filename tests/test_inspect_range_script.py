"""Tests for the git-usage skill's tidy commit-range safety-gate script."""

from __future__ import annotations

from types import ModuleType

import pytest
from conftest import FakeSubprocess, load_skill_script, run_script_main


@pytest.fixture
def mod() -> ModuleType:
    """Load the inspect_range script as a module."""
    return load_skill_script("git-usage", "inspect_range.py")


class TestMain:
    """Tests for the CLI entrypoint against real git repos."""

    def test_clean_unpushed_range_is_safe(
        self,
        mod: ModuleType,
        fake_subprocess: FakeSubprocess,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        fake_subprocess.on("status", "--porcelain", stdout="")
        fake_subprocess.on("rev-parse", "--abbrev-ref", "@{u}", stdout="origin/main\n")
        fake_subprocess.on(
            "log",
            "--reverse",
            stdout=fake_subprocess.sha_subjects(
                ("abc123", "first"), ("def456", "second")
            ),
        )
        fake_subprocess.on("rev-list", "--min-parents=2", stdout="")
        fake_subprocess.on_match(
            lambda argv: "^@{u}" in argv, stdout="abc123\ndef456\n"
        )
        fake_subprocess.on("rev-list", stdout="abc123\ndef456\n")

        code, result = run_script_main(mod, capsys)

        assert code == 0
        assert result["safe_to_rewrite"] is True
        assert result["commit_count"] == 2
        assert result["has_merge_commits"] is False
        assert result["working_tree_dirty"] is False

    def test_dirty_working_tree_is_unsafe(
        self,
        mod: ModuleType,
        fake_subprocess: FakeSubprocess,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        fake_subprocess.on("status", "--porcelain", stdout=" M a.txt\n")
        fake_subprocess.on("rev-parse", "--abbrev-ref", "@{u}", stdout="origin/main\n")
        fake_subprocess.on(
            "log", "--reverse", stdout=fake_subprocess.sha_subjects(("abc123", "first"))
        )
        fake_subprocess.on("rev-list", "--min-parents=2", stdout="")
        fake_subprocess.on_match(lambda argv: "^@{u}" in argv, stdout="abc123\n")
        fake_subprocess.on("rev-list", stdout="abc123\n")

        code, result = run_script_main(mod, capsys)

        assert code == 1
        assert result["safe_to_rewrite"] is False
        assert result["working_tree_dirty"] is True

    def test_merge_commit_in_range_is_unsafe(
        self,
        mod: ModuleType,
        fake_subprocess: FakeSubprocess,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        fake_subprocess.on("status", "--porcelain", stdout="")
        fake_subprocess.on("rev-parse", "--abbrev-ref", "@{u}", stdout="origin/main\n")
        fake_subprocess.on(
            "log",
            "--reverse",
            stdout=fake_subprocess.sha_subjects(
                ("abc123", "feature work"), ("def456", "merge feature")
            ),
        )
        fake_subprocess.on("rev-list", "--min-parents=2", stdout="def456\n")
        fake_subprocess.on_match(
            lambda argv: "^@{u}" in argv, stdout="abc123\ndef456\n"
        )
        fake_subprocess.on("rev-list", stdout="abc123\ndef456\n")

        code, result = run_script_main(mod, capsys)

        assert code == 1
        assert result["safe_to_rewrite"] is False
        assert result["has_merge_commits"] is True

    def test_explicit_base_including_pushed_commit_is_unsafe(
        self,
        mod: ModuleType,
        fake_subprocess: FakeSubprocess,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        fake_subprocess.on("status", "--porcelain", stdout="")
        fake_subprocess.on(
            "log",
            "--reverse",
            stdout=fake_subprocess.sha_subjects(
                ("abc123", "pushed commit"), ("def456", "unpushed commit")
            ),
        )
        fake_subprocess.on("rev-list", "--min-parents=2", stdout="")
        fake_subprocess.on_match(lambda argv: "^@{u}" in argv, stdout="def456\n")
        fake_subprocess.on("rev-list", stdout="abc123\ndef456\n")

        code, result = run_script_main(mod, capsys, "root")

        assert code == 1
        assert result["safe_to_rewrite"] is False
        assert result["has_pushed_commits"] is True

    def test_no_upstream_falls_back_to_root(
        self,
        mod: ModuleType,
        fake_subprocess: FakeSubprocess,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        fake_subprocess.on("status", "--porcelain", stdout="")
        fake_subprocess.on("rev-parse", "--abbrev-ref", "@{u}", returncode=128)
        fake_subprocess.on(
            "log",
            "--reverse",
            stdout=fake_subprocess.sha_subjects(
                ("abc123", "first"), ("def456", "second")
            ),
        )
        fake_subprocess.on("rev-list", "--min-parents=2", stdout="")
        fake_subprocess.on_match(
            lambda argv: "^@{u}" in argv, stdout="abc123\ndef456\n"
        )
        fake_subprocess.on("rev-list", stdout="abc123\ndef456\n")

        code, result = run_script_main(mod, capsys)

        assert code == 0
        assert result["safe_to_rewrite"] is True
        assert result["commit_count"] == 2
        assert result["base"] == "--root"

    def test_no_commits_exits_with_no_resolvable_base(
        self,
        mod: ModuleType,
        fake_subprocess: FakeSubprocess,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        fake_subprocess.on("status", "--porcelain", stdout="")
        fake_subprocess.on("rev-parse", "--abbrev-ref", "@{u}", returncode=128)
        fake_subprocess.on("log", "--reverse", returncode=128)

        code, _ = run_script_main(mod, capsys)

        assert code == 2
