from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING
from unittest.mock import call, patch

import pytest
from support.contribute_patch import patch_contribute, set_contribute

from llm_prompts.common.exit_reason import ExitReason
from llm_prompts.github import contribute, ready_wait
from llm_prompts.watch.sources.pr.blockers import merge_blockers

if TYPE_CHECKING:
    from pathlib import Path


pytestmark = pytest.mark.usefixtures("no_open_threads")


@pytest.fixture
def no_open_threads(monkeypatch: pytest.MonkeyPatch) -> None:
    set_contribute(monkeypatch, "thread_blockers", lambda _slug, _number: [])


@pytest.mark.real_io
@pytest.mark.parametrize("ci", ["pending", "approval", "none"])
def test_unfinished_ci_still_marks_the_pr_ready_and_names_the_watch_when_pending(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, ci: str
) -> None:
    with (
        patch_contribute("GithubPrSource") as source,
        patch("llm_prompts.github.api.merge_state", return_value="auto-merge on"),
        patch_contribute(
            "_run_with_retries",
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
        "Wait with: fai-prompts watch gh-pr --repo octo/widgets 7 --until ci.\n"
    ) * (ci == "pending")


def test_ready_on_a_merged_pr_says_so_and_succeeds(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    with (
        patch_contribute("GithubPrSource") as source,
        patch_contribute("_run_with_retries") as run,
    ):
        source.return_value.poll.return_value = {"merged": "true", "state": "CLOSED"}
        assert contribute.run_ready(tmp_path, 7, "agent", "octo/widgets") == 0
    run.assert_not_called()
    assert capsys.readouterr().out == "#7: already merged\n"


def test_ready_does_not_stop_on_a_stale_conflicts_label() -> None:
    assert merge_blockers(["blocked:conflicts"], False) == []
    assert merge_blockers(["blocked:conflicts"], True) == ["a merge conflict"]
    assert merge_blockers(["blocked:checks"], False) == ["blocked:checks"]


def test_a_checks_label_is_stale_once_ci_passes() -> None:
    assert merge_blockers(["blocked:checks"], False, True) == []
    assert merge_blockers(["blocked:checks", "blocked:x"], False, True) == ["blocked:x"]


def test_a_threads_label_is_stale_when_threads_are_read_live() -> None:
    assert merge_blockers(["blocked:threads"], False, threads_live=True) == []
    assert merge_blockers(
        ["blocked:threads", "blocked:x"], False, threads_live=True
    ) == ["blocked:x"]
    assert merge_blockers(["blocked:threads"], False) == ["blocked:threads"]


@pytest.mark.real_io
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
        patch_contribute("GithubPrSource") as source,
        patch("llm_prompts.github.api.merge_state", return_value="auto-merge on"),
        patch_contribute(
            "_run_with_retries",
            side_effect=["review:agent", "", "", ""],
        ),
    ):
        source.return_value.poll.return_value = fields
        assert contribute.run_ready(tmp_path, 7, "agent", "octo/widgets") == 0


def test_a_rejected_token_only_warns_when_the_pr_event_rerun_fails(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rejected = ExitReason("bad_github_token", "GitHub rejected the token")
    with patch("llm_prompts.github.api.request", side_effect=rejected):
        ready_wait._rerun_pr_event("octo", "widgets", 7, "abc123")
    assert "GitHub rejected the token" in capsys.readouterr().err


@pytest.mark.parametrize("tier", ["agent", "human", "maintainers"])
def test_the_review_tier_is_posted_as_a_status_named_after_the_tier(
    tier: str,
) -> None:
    with patch(
        "llm_prompts.github.api.request", return_value={"workflow_runs": []}
    ) as request:
        ready_wait.post_review_tier("octo", "widgets", 7, "abc123", tier)

    assert request.call_args_list[0] == call(
        "POST",
        "/repos/octo/widgets/statuses/abc123",
        {"state": "success", "context": "review-tier", "description": tier},
    )


def test_a_forbidden_review_tier_post_fails_instead_of_skipping() -> None:
    error = subprocess.CalledProcessError(1, ["POST"], stderr="HTTP 403: nope")
    with (
        patch("llm_prompts.github.api.request", side_effect=error),
        pytest.raises(subprocess.CalledProcessError),
    ):
        ready_wait.post_review_tier("octo", "widgets", 7, "abc123", "agent")


def test_a_push_re_ready_posts_the_tier_status_for_the_new_head_before_labelling(
    tmp_path: Path,
) -> None:
    from llm_prompts.github.contribute.label import labelled

    order: list[str] = []
    with (
        patch("llm_prompts.github.api.base_repo", return_value=("o", "r")),
        patch.object(labelled, "_fetch_head", return_value="newsha"),
        patch.object(
            labelled,
            "post_review_tier",
            side_effect=lambda *args: order.append(f"status {args}"),
        ),
        patch.object(labelled, "_gh_installed", return_value=True),
        patch.object(
            labelled, "_run_with_retries", side_effect=lambda *a: order.append("label")
        ),
    ):
        labelled.mark_ready_labelled(tmp_path, 7, "human", False)

    assert order == [f"status {('o', 'r', 7, 'newsha', 'human')}", "label"]
