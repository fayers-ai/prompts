from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

from llm_prompts.github import contribute
from llm_prompts.watch.sources.pr.blockers import merge_blockers

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize("ci", ["pending", "approval", "none"])
def test_unfinished_ci_still_marks_the_pr_ready_and_names_the_watch_when_pending(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, ci: str
) -> None:
    with (
        patch("llm_prompts.github.contribute.GithubPrSource") as source,
        patch("llm_prompts.github.api.merge_state", return_value="auto-merge on"),
        patch(
            "llm_prompts.github.contribute._run_with_retries",
            side_effect=["review:agent", "", "", ""],
        ) as run,
    ):
        source.return_value.poll.return_value = {
            "ci": ci,
            "labels": "blocked:checks",
            "conflicts": "false",
            "auto_merge": "false",
        }
        assert contribute.run_ready(tmp_path, 7, "agent", "octo/widgets") == 0

    assert run.call_args.args[0][:3] == ["gh", "pr", "merge"]
    out = capsys.readouterr()
    assert out.out == "#7: ready, auto-merge on\n"
    assert out.err == (
        "Wait with: llm-prompts watch gh-pr --repo octo/widgets 7 --until ci.\n"
    ) * (ci == "pending")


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
    fields = {
        "ci": "pass",
        "labels": "blocked:conflicts",
        "conflicts": "false",
        "auto_merge": "false",
    }
    with (
        patch("llm_prompts.github.contribute.GithubPrSource") as source,
        patch("llm_prompts.github.api.merge_state", return_value="auto-merge on"),
        patch(
            "llm_prompts.github.contribute._run_with_retries",
            side_effect=["review:agent", "", "", ""],
        ),
    ):
        source.return_value.poll.return_value = fields
        assert contribute.run_ready(tmp_path, 7, "agent", "octo/widgets") == 0
