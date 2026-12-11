from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING
from unittest.mock import call, patch

import pytest
from support.git_repo import git, tagged_remote

from llm_prompts.github import contribute, ready_wait
from llm_prompts.guards.receipts import add_review, review_key
from llm_prompts.watch.sources.pr.blockers import merge_blockers

if TYPE_CHECKING:
    from pathlib import Path


pytestmark = pytest.mark.usefixtures("no_open_threads", "no_yappy_tiers")


@pytest.fixture
def no_open_threads(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(contribute, "thread_blockers", lambda _slug, _number: [])


@pytest.fixture
def no_yappy_tiers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ready_wait, "yappy_labels", lambda _slug: [])


@pytest.mark.real_io
@pytest.mark.parametrize("label", ["slightly yappy", "yappy"])
def test_ready_refuses_a_pr_with_a_yappy_label(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    label: str,
) -> None:
    monkeypatch.setattr(
        ready_wait, "yappy_labels", lambda _slug: ["slightly yappy", "yappy"]
    )
    with (
        patch("llm_prompts.github.contribute.GithubPrSource") as source,
        patch("llm_prompts.github.contribute._run_with_retries") as run,
    ):
        source.return_value.poll.return_value = {
            "ci": "pass",
            "labels": f"review:agent,{label}",
            "conflicts": "false",
            "auto_merge": "false",
        }
        assert contribute.run_ready(tmp_path, 7, "agent", "octo/widgets") == 1

    run.assert_not_called()
    assert capsys.readouterr().out == f"#7: not marked ready (blocked by {label})\n"


@pytest.mark.real_io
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


def test_ready_on_a_merged_pr_says_so_and_succeeds(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    with (
        patch("llm_prompts.github.contribute.GithubPrSource") as source,
        patch("llm_prompts.github.contribute._run_with_retries") as run,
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
        patch("llm_prompts.github.contribute.GithubPrSource") as source,
        patch("llm_prompts.github.api.merge_state", return_value="auto-merge on"),
        patch(
            "llm_prompts.github.contribute._run_with_retries",
            side_effect=["review:agent", "", "", ""],
        ),
    ):
        source.return_value.poll.return_value = fields
        assert contribute.run_ready(tmp_path, 7, "agent", "octo/widgets") == 0


def _pr_clone(tmp_path: Path, *, pull_ref: bool) -> tuple[Path, str]:
    """Clone a remote with PR 7's head on feat, and its pull ref if ``pull_ref``."""
    remote = tagged_remote(tmp_path)
    git(remote, "checkout", "-q", "-b", "feat")
    (remote / "feat.txt").write_text("feat\n")
    git(remote, "add", "feat.txt")
    git(remote, "commit", "-q", "-m", "feat")
    head = git(remote, "rev-parse", "HEAD")
    if pull_ref:
        git(remote, "update-ref", "refs/pull/7/head", head)
    git(remote, "checkout", "-q", "main")
    repo = tmp_path / "repo"
    git(tmp_path, "clone", "-q", str(remote), str(repo))
    git(
        repo, "config", f"url.{remote}.insteadOf", "https://github.com/octo/widgets.git"
    )
    return repo, head


@pytest.mark.real_io
@pytest.mark.parametrize("pi_env", ["CLINE_HOOKS_FRONTEND", "PI_CODING_AGENT"])
def test_a_pi_session_readies_only_a_reviewed_pr_head_and_posts_local_review(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    pi_env: str,
) -> None:
    monkeypatch.delenv("CLINE_HOOKS_FRONTEND", raising=False)
    monkeypatch.setenv(pi_env, "pi")
    repo, head = _pr_clone(tmp_path, pull_ref=True)

    def ready() -> int:
        with (
            patch("llm_prompts.github.contribute.GithubPrSource") as source,
            patch("llm_prompts.github.api.merge_state", return_value="auto-merge on"),
            patch(
                "llm_prompts.github.contribute._run_with_retries",
                side_effect=["review:agent", "", "", ""],
            ),
        ):
            source.return_value.poll.return_value = {
                "ci": "pass",
                "labels": "",
                "conflicts": "false",
                "auto_merge": "false",
            }
            return contribute.run_ready(repo, 7, "agent", "octo/widgets")

    with patch("llm_prompts.github.api.request") as request:
        assert ready() == 1
        assert "MUST run the pr-review skill" in capsys.readouterr().out
        request.assert_not_called()

        add_review(repo, review_key(repo, head))
        assert ready() == 0

    assert request.call_args_list[0] == call(
        "POST",
        f"/repos/octo/widgets/statuses/{head}",
        {
            "state": "success",
            "context": "local-review",
            "description": "A clean pr-review covers this head's diff",
        },
    )


@pytest.mark.real_io
def test_ready_fetches_the_api_head_before_github_makes_the_pull_ref(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PI_CODING_AGENT", "pi")
    repo, head = _pr_clone(tmp_path, pull_ref=False)
    add_review(repo, review_key(repo, head))
    with patch(
        "llm_prompts.github.api.request", return_value={"workflow_runs": []}
    ) as request:
        assert ready_wait.post_local_review(repo, "octo", "widgets", 7, head) == []
    assert (
        call("POST", f"/repos/octo/widgets/statuses/{head}", ready_wait.LOCAL_REVIEW)
        in request.call_args_list
    )


@pytest.mark.parametrize(
    ("stderr", "raises"),
    [("HTTP 403: Resource not accessible", False), ("HTTP 422: x", True)],
)
def test_a_forbidden_local_review_post_warns_and_skips_only_on_403(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], stderr: str, raises: bool
) -> None:
    error = subprocess.CalledProcessError(1, ["POST"], stderr=stderr)
    with (
        patch("llm_prompts.github.ready_wait.subprocess.run") as run,
        patch.object(ready_wait, "reviewed", return_value=True),
        patch("llm_prompts.github.api.request", side_effect=error),
    ):
        run.return_value.stdout = "abc123\n"
        if raises:
            with pytest.raises(subprocess.CalledProcessError):
                ready_wait.post_local_review(tmp_path, "octo", "widgets", 7)
        else:
            assert ready_wait.post_local_review(tmp_path, "octo", "widgets", 7) == []
            assert "#7: skipped the local-review status" in capsys.readouterr().err


def test_outside_pi_an_unreviewed_head_warns_that_it_needs_a_human(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("CLINE_HOOKS_FRONTEND", raising=False)
    with (
        patch("llm_prompts.github.ready_wait.subprocess.run") as run,
        patch.object(ready_wait, "reviewed", return_value=False),
        patch("llm_prompts.github.api.request") as request,
    ):
        run.return_value.stdout = "abc1234def\n"
        assert ready_wait.post_local_review(tmp_path, "octo", "widgets", 7) == []
    request.assert_not_called()
    assert (
        "#7: no clean pr-review covers head abc1234, so a review:agent PR needs a human"
        in capsys.readouterr().err
    )


def test_a_pi_session_with_require_local_review_off_warns_and_goes_on(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    isolated_config_dir: Path,
) -> None:
    monkeypatch.setenv("PI_CODING_AGENT", "true")
    (isolated_config_dir / "config.toml").write_text(
        "[reviews]\nrequire_local_review = false\n"
    )
    with (
        patch("llm_prompts.github.ready_wait.subprocess.run") as run,
        patch.object(ready_wait, "reviewed", return_value=False),
    ):
        run.return_value.stdout = "abc1234def\n"
        assert ready_wait.post_local_review(tmp_path, "octo", "widgets", 7) == []
    assert "so a review:agent PR needs a human" in capsys.readouterr().err


def test_a_new_local_review_status_reruns_the_prs_latest_pr_event_run(
    tmp_path: Path,
) -> None:
    runs = {
        "workflow_runs": [
            {"id": 3, "name": "CI", "display_title": "7"},
            {"id": 2, "name": "PR event", "display_title": "dequeued-7-2"},
            {"id": 1, "name": "PR event", "display_title": "7"},
        ]
    }
    with (
        patch("llm_prompts.github.ready_wait.subprocess.run") as run,
        patch.object(ready_wait, "reviewed", return_value=True),
        patch("llm_prompts.github.api.request", return_value=runs) as request,
    ):
        run.return_value.stdout = "abc123\n"
        assert ready_wait.post_local_review(tmp_path, "octo", "widgets", 7) == []
    assert request.call_args_list[1:] == [
        call(
            "GET",
            "/repos/octo/widgets/actions/runs?head_sha=abc123&event=pull_request",
        ),
        call("POST", "/repos/octo/widgets/actions/runs/1/rerun"),
    ]
