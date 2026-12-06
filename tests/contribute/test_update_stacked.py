"""Tests for contribute update on PRs based on another PR's branch."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING, Any

from llm_prompts.github import contribute

if TYPE_CHECKING:
    from pathlib import Path

    from conftest import ContributeRemote, FakeSubprocess
    import pytest


def _current_only(fake: FakeSubprocess, *pairs: tuple[str, str]) -> None:
    def side_effect(
        argv: list[str], kwargs: dict[str, Any]
    ) -> subprocess.CompletedProcess[str] | None:
        if tuple(argv[-2:]) not in pairs:
            raise subprocess.CalledProcessError(1, argv, stderr="")
        return None

    fake.on("merge-base", "--is-ancestor", side_effect=side_effect)


def test_update_rebases_a_named_stacked_pr_onto_its_base_pr(
    contribute_remote: ContributeRemote,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    contribute_remote.main()
    for number, base in ((3, "main"), (6, "someone/3")):
        contribute_remote.unmanaged_pr(f"someone/{number}", number, [])
        contribute_remote.head(number, f"s{number}", base)
    _current_only(contribute_remote.fake, ("origin/main", "s3"))

    status = contribute.run_update(tmp_path, True, (6,))

    out = capsys.readouterr().out
    updates = contribute_remote.fake.matching("gh", "pr", "update-branch")
    assert [argv[3] for argv in updates] == ["6"]
    assert "someone/6: rebased onto someone/3" in out
    assert status == 0


def test_update_rechecks_a_stacked_pr_after_rebasing_its_base_pr(
    contribute_remote: ContributeRemote,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    contribute_remote.main()
    for number, base in ((3, "main"), (6, "someone/3")):
        contribute_remote.unmanaged_pr(f"someone/{number}", number, [])
        contribute_remote.head(number, f"s{number}", base)
    _current_only(contribute_remote.fake, ("origin/main", "s3b"), ("s3", "s6"))
    contribute_remote.fake.on(
        "gh",
        "pr",
        "update-branch",
        "3",
        side_effect=lambda argv, kwargs: contribute_remote.head(3, "s3b"),
    )

    status = contribute.run_update(tmp_path, True)

    out = capsys.readouterr().out
    updates = contribute_remote.fake.matching("gh", "pr", "update-branch")
    assert [argv[3] for argv in updates] == ["3", "6"]
    assert "someone/6: rebased onto someone/3" in out
    assert status == 0
