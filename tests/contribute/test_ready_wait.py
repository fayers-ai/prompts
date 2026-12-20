from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call, patch

import pytest
from support.contribute_patch import patch_contribute, set_contribute
from support.git_repo import git, tagged_remote

from llm_prompts.common.exit_reason import ExitReason
from llm_prompts.github import contribute, pr, ready_wait
from llm_prompts.guards.receipts import (
    REVIEW_SCOPED,
    REVIEWED,
    add_review,
    record_review,
    review_key,
)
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
    monkeypatch.setattr(
        "llm_prompts.github.api.base_repo", lambda _repo: ("octo", "widgets")
    )
    repo, head = _pr_clone(tmp_path, pull_ref=True)

    def ready() -> int:
        with (
            patch_contribute("GithubPrSource") as source,
            patch("llm_prompts.github.api.merge_state", return_value="auto-merge on"),
            patch_contribute(
                "_run_with_retries",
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
    monkeypatch.setattr(
        "llm_prompts.github.api.base_repo", lambda _repo: ("octo", "widgets")
    )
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


@pytest.fixture
def reviewed_clone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str]:
    """Return a PR clone on its head, with receipts from the session ``reviewer``."""
    monkeypatch.setenv("PI_CODING_AGENT", "true")
    monkeypatch.setattr(
        "llm_prompts.github.api.base_repo", lambda _repo: ("octo", "widgets")
    )
    repo, head = _pr_clone(tmp_path, pull_ref=True)
    git(repo, "checkout", "-q", head)
    monkeypatch.setenv("PI_SESSION_ID", "reviewer")
    for command in (REVIEW_SCOPED, REVIEWED):
        assert record_review(repo, command) == 0
    return repo, head


@pytest.mark.real_io
def test_local_review_names_the_review_session_and_the_sha_it_reviewed(
    monkeypatch: pytest.MonkeyPatch, reviewed_clone: tuple[Path, str]
) -> None:
    repo, head = reviewed_clone
    monkeypatch.setenv("PI_SESSION_ID", "pusher")
    with patch(
        "llm_prompts.github.api.request", return_value={"workflow_runs": []}
    ) as request:
        assert ready_wait.post_local_review(repo, "octo", "widgets", 7, head) == []
    assert request.call_args_list[0] == call(
        "POST",
        f"/repos/octo/widgets/statuses/{head}",
        {
            "state": "success",
            "context": "local-review",
            "description": f"A clean pr-review by session reviewer covers {head[:12]}",
        },
    )


@pytest.mark.real_io
def test_a_pi_session_may_not_ready_a_pr_on_its_own_review_receipt(
    reviewed_clone: tuple[Path, str],
) -> None:
    repo, head = reviewed_clone
    with patch("llm_prompts.github.api.request") as request:
        (block,) = ready_wait.post_local_review(repo, "octo", "widgets", 7, head)
    request.assert_not_called()
    assert "a separate reviewer session" in block


@pytest.mark.real_io
def test_a_receipt_for_an_older_head_with_the_same_diff_sets_no_local_review(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    reviewed_clone: tuple[Path, str],
) -> None:
    repo, head = reviewed_clone
    monkeypatch.setenv("PI_SESSION_ID", "pusher")
    remote = tmp_path / "remote"
    git(remote, "checkout", "-q", "feat")
    git(remote, "commit", "-q", "--amend", "-m", "feat again")
    new_head = git(remote, "rev-parse", "HEAD")
    git(remote, "update-ref", "refs/pull/7/head", new_head)
    with patch("llm_prompts.github.api.request") as request:
        (block,) = ready_wait.post_local_review(repo, "octo", "widgets", 7, new_head)
    request.assert_not_called()
    assert block == (
        f"#7: the clean pr-review covers {head[:12]}, not head {new_head[:12]}."
        " Re-run the independent review on the new head."
    )


@pytest.mark.real_io
def test_ready_wait_names_its_own_review_of_the_head_a_rebase_made(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    reviewed_clone: tuple[Path, str],
) -> None:
    repo, _ = reviewed_clone
    monkeypatch.setenv("PI_SESSION_ID", "pusher")
    remote = tmp_path / "remote"
    git(remote, "checkout", "-q", "feat")
    git(remote, "commit", "-q", "--amend", "-m", "rebased")
    new_head = git(remote, "rev-parse", "HEAD")
    git(remote, "update-ref", "refs/pull/7/head", new_head)
    git(repo, "fetch", "-q", "origin", "feat")
    git(repo, "checkout", "-q", new_head)
    with (
        patch("llm_prompts.github.pr.judge_harness", return_value="judge"),
        patch("llm_prompts.github.pr.AGENTS", {"judge": MagicMock(judge_model="m")}),
        patch("llm_prompts.github.pr.REVIEWER_TOOLS", {"judge": ""}),
        patch("llm_prompts.github.pr.brief", return_value="brief"),
        patch("llm_prompts.github.pr.review_context", return_value="context"),
        patch("llm_prompts.github.pr._require_pr_head", return_value=new_head),
        patch("llm_prompts.github.pr._fresh_tip", return_value="origin/main"),
        patch("llm_prompts.github.pr._ask", return_value="OUTCOME review\nCLEAN"),
    ):
        assert pr.review_and_fix(repo, 7, "feat", "origin/main", lambda: True)
    with patch(
        "llm_prompts.github.api.request", return_value={"workflow_runs": []}
    ) as request:
        assert ready_wait.post_local_review(repo, "octo", "widgets", 7, new_head) == []
    assert request.call_args_list[0].args[2]["description"] == (
        f"A clean pr-review by judge m covers {new_head[:12]}"
    )


@pytest.mark.real_io
def test_a_receipt_for_another_diff_sets_no_local_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PI_CODING_AGENT", "true")
    monkeypatch.setattr(
        "llm_prompts.github.api.base_repo", lambda _repo: ("octo", "widgets")
    )
    repo, head = _pr_clone(tmp_path, pull_ref=True)
    add_review(repo, review_key(repo, head))
    remote = tmp_path / "remote"
    git(remote, "checkout", "-q", "feat")
    (remote / "feat.txt").write_text("changed\n")
    git(remote, "commit", "-q", "-am", "change")
    new_head = git(remote, "rev-parse", "HEAD")
    git(remote, "update-ref", "refs/pull/7/head", new_head)
    with patch("llm_prompts.github.api.request") as request:
        (block,) = ready_wait.post_local_review(repo, "octo", "widgets", 7, new_head)
    request.assert_not_called()
    assert "MUST run the pr-review skill" in block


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


def test_a_rejected_token_only_warns_when_the_pr_event_rerun_fails(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rejected = ExitReason("bad_github_token", "GitHub rejected the token")
    with patch("llm_prompts.github.api.request", side_effect=rejected):
        ready_wait._rerun_pr_event("octo", "widgets", 7, "abc123")
    assert "GitHub rejected the token" in capsys.readouterr().err


def test_a_forbidden_status_post_or_empty_sha_blocks_a_pi_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PI_CODING_AGENT", "true")
    forbidden = subprocess.CalledProcessError(1, ["POST"], stderr="HTTP 403: no")
    with (
        patch("llm_prompts.github.ready_wait.subprocess.run") as run,
        patch.object(ready_wait, "reviewed", return_value=True),
        patch("llm_prompts.github.api.request", side_effect=forbidden),
    ):
        run.return_value.stdout = "abc123\n"
        assert ready_wait.post_local_review(tmp_path, "octo", "widgets", 7)
        run.return_value.stdout = ""
        assert ready_wait.post_local_review(tmp_path, "octo", "widgets", 7)


def test_a_blocked_local_review_leaves_the_pr_unlabelled_and_draft(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from llm_prompts.github.contribute.label import labelled

    with (
        patch("llm_prompts.github.api.base_repo", return_value=("o", "r")),
        patch.object(labelled, "post_local_review", return_value=["no review"]),
        patch.object(labelled, "_run_with_retries") as run,
    ):
        assert labelled.mark_ready_labelled(tmp_path, 7, "agent", True) is False
    run.assert_not_called()
    assert "#7: not marked ready, left as it was (no review)" in capsys.readouterr().err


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
        patch.object(labelled, "post_local_review", return_value=[]),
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
        assert labelled.mark_ready_labelled(tmp_path, 7, "human", False) is True

    assert order == [f"status {('o', 'r', 7, 'newsha', 'human')}", "label"]


@pytest.mark.real_io
@pytest.mark.parametrize("with_origin_head", [False, True])
def test_a_pi_session_blocks_readying_from_a_checkout_of_another_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, with_origin_head: bool
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "commit", "-q", "--allow-empty", "-m", "base")
    git(repo, "remote", "add", "origin", "https://github.com/other/thing.git")
    if with_origin_head:
        git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(
            repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"
        )
    monkeypatch.setattr(ready_wait, "guards_active", lambda: True)
    monkeypatch.setattr(ready_wait, "configured", lambda _key: True)
    monkeypatch.setattr(ready_wait, "_fetch_head", lambda *_args: "a" * 40)
    blocks = ready_wait.post_local_review(repo, "fayers-ai", "ci", 556)
    assert len(blocks) == 1
    assert "from a checkout of fayers-ai/ci" in blocks[0]
