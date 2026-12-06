from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

from llm_prompts.github import contribute
from llm_prompts.watch.sources.pr.blockers import merge_blockers

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_pending_ci_refusal_names_the_watch_command(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    with patch("llm_prompts.github.contribute.GithubPrSource") as source:
        source.return_value.poll.return_value = {
            "ci": "pending",
            "labels": "docs",
            "conflicts": "false",
        }
        assert contribute.run_ready(tmp_path, 7, "agent", "octo/widgets") == 1

    assert capsys.readouterr().err == (
        "Wait with: llm-prompts watch gh-pr --repo octo/widgets 7 --until ci.\n"
    )


def test_ready_does_not_stop_on_a_stale_conflicts_label() -> None:
    assert merge_blockers(["blocked:conflicts"], False) == []
    assert merge_blockers(["blocked:conflicts"], True) == ["a merge conflict"]
    assert merge_blockers(["blocked:checks"], False) == ["blocked:checks"]


def test_a_checks_label_is_stale_once_ci_passes() -> None:
    assert merge_blockers(["blocked:checks"], False, True) == []
    assert merge_blockers(["blocked:checks", "blocked:x"], False, True) == ["blocked:x"]


def test_ready_with_a_stale_conflicts_label_marks_the_pr_ready(
    tmp_path: Path,
) -> None:
    fields = {"ci": "pass", "labels": "blocked:conflicts", "conflicts": "false"}
    with (
        patch("llm_prompts.github.contribute.GithubPrSource") as source,
        patch(
            "llm_prompts.github.contribute._run_with_retries",
            side_effect=["review:agent", "", "", ""],
        ),
    ):
        source.return_value.poll.return_value = fields
        assert contribute.run_ready(tmp_path, 7, "agent", "octo/widgets") == 0
