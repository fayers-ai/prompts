from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

from llm_prompts.github import contribute
from llm_prompts.github.ready_wait import poll_ready
from llm_prompts.watch.sources.pr.blockers import merge_blockers

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_wait_watches_pending_ci_then_polls_again() -> None:
    source = MagicMock()
    source.poll.side_effect = [{"ci": "pending"}, {"ci": "pass"}]
    with patch("llm_prompts.github.ready_wait.watch") as watched:
        assert poll_ready(source, True) == {"ci": "pass"}
    watched.assert_called_once()


def test_no_wait_polls_once() -> None:
    source = MagicMock()
    source.poll.return_value = {"ci": "pending"}
    with patch("llm_prompts.github.ready_wait.watch") as watched:
        assert poll_ready(source, False) == {"ci": "pending"}
    watched.assert_not_called()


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

    assert (
        "llm-prompts watch gh-pr --repo octo/widgets 7 --until ci"
        in capsys.readouterr().err
    )


def test_wait_does_not_stop_on_a_stale_conflicts_label() -> None:
    assert merge_blockers(["blocked:conflicts"], False) == []
    assert merge_blockers(["blocked:conflicts"], True) == ["a merge conflict"]
    assert merge_blockers(["blocked:checks"], False) == ["blocked:checks"]


def test_a_checks_label_is_stale_once_ci_passes() -> None:
    assert merge_blockers(["blocked:checks"], False, True) == []
    assert merge_blockers(["blocked:checks", "blocked:x"], False, True) == ["blocked:x"]


def test_ready_wait_with_a_stale_conflicts_label_marks_the_pr_ready(
    tmp_path: Path,
) -> None:
    fields = {"ci": "pass", "labels": "blocked:conflicts", "conflicts": "false"}
    with (
        patch("llm_prompts.github.contribute.GithubPrSource") as source,
        patch("llm_prompts.github.contribute.poll_ready", return_value=fields) as poll,
        patch(
            "llm_prompts.github.contribute._run_with_retries",
            side_effect=["review:agent", "", "", ""],
        ),
    ):
        assert contribute.run_ready(tmp_path, 7, "agent", "octo/widgets", True) == 0
    poll.assert_called_once_with(source.return_value, True)
