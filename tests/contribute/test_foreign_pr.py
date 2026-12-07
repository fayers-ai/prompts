from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

import pytest
from test_github_pr import FakeGithub

from llm_prompts.github import contribute, pr
from llm_prompts.github.state.foreign import foreign_pr_report

if TYPE_CHECKING:
    from pathlib import Path

    from conftest import ContributeRemote, FakeSubprocess

PASSED = [{"status": "completed", "conclusion": "success"}]
APPROVAL = {"id": 1, "user": {"login": "reviewer"}, "state": "APPROVED"}


def serve(
    github: FakeGithub,
    runs: list[dict[str, Any]] | None = None,
    labels: tuple[str, ...] = (),
    **pull: Any,
) -> None:
    """Serve PR o/r#7 with ``runs``, ``labels`` and the ``pull`` fields set."""
    github.pr(PASSED if runs is None else runs, labels=labels)
    cast("dict[str, Any]", github.bodies["repos/o/r/pulls/7"]).update(pull)


@pytest.mark.parametrize(
    ("served", "state", "action"),
    [
        (
            {"draft": True},
            "draft, auto-merge off, CI pass, labels none, not approved",
            "the author marks it ready",
        ),
        (
            {
                "runs": [{"status": "in_progress", "conclusion": None}],
                "labels": ("review:agent",),
                "auto_merge": {},
            },
            "ready, auto-merge on, CI pending, labels review:agent, not approved",
            "CI finishes",
        ),
        (
            {"suites": [{"id": 1, "conclusion": "action_required"}]},
            "ready, auto-merge off, CI approval, labels none, not approved",
            "a reviewer approves the workflow run",
        ),
        (
            {"runs": [{"status": "completed", "conclusion": "failure"}]},
            "ready, auto-merge off, CI fail, labels none, not approved",
            "the author fixes CI",
        ),
        (
            {"mergeable": False},
            "ready, auto-merge off, CI pass, labels none, not approved",
            "the author rebases it",
        ),
        (
            {"labels": ("review:owner",)},
            "ready, auto-merge off, CI pass, labels review:owner, not approved",
            "a reviewer approves it",
        ),
        (
            {"labels": ("review:owner",), "reviews": [APPROVAL], "auto_merge": {}},
            "ready, auto-merge on, CI pass, labels review:owner, approved",
            "the merge queue merges it",
        ),
    ],
)
def test_report_gives_the_live_state_and_who_acts_next(
    fake_subprocess: FakeSubprocess, served: dict[str, Any], state: str, action: str
) -> None:
    github = FakeGithub(fake_subprocess)
    served = dict(served)
    reviews = served.pop("reviews", [])
    suites = served.pop("suites", [])
    serve(github, **served)
    github.bodies["repos/o/r/pulls/7/reviews?per_page=100"] = reviews
    github.bodies["repos/o/r/commits/abc123/check-suites?per_page=100"] = {
        "check_suites": suites
    }

    assert (
        foreign_pr_report("o/r", 7)
        == f"#7: not one of your open PRs\n#7: {state}. Next: {action}"
    )


def test_report_says_when_the_live_state_cannot_be_read(
    fake_subprocess: FakeSubprocess,
) -> None:
    FakeGithub(fake_subprocess)

    assert foreign_pr_report("o/r", 7).startswith(
        "#7: not one of your open PRs (live state unavailable: "
    )


def test_update_of_a_pr_that_is_not_the_users_reports_its_state_and_fails(
    contribute_remote: ContributeRemote,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    contribute_remote.main()
    contribute_remote.unmanaged_pr("someone/3", 3, [])
    contribute_remote.head(3, "s3")
    github = FakeGithub(contribute_remote.fake)
    serve(github, draft=True)
    github.bodies = {
        key.replace("repos/o/r/", "repos/octo/widgets/").replace("/7", "/99"): body
        for key, body in github.bodies.items()
    }

    status = contribute.run_update(tmp_path, True, (99,))

    assert (
        "#99: not one of your open PRs\n#99: draft, auto-merge off, CI pass, "
        "labels none, not approved. Next: the author marks it ready"
    ) in capsys.readouterr().out
    assert contribute_remote.fake.matching("gh", "pr", "update-branch") == []
    assert status == 1


def test_ready_of_a_pr_that_is_not_the_users_reports_its_state(
    contribute_remote: ContributeRemote,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    contribute_remote.main()
    contribute_remote.unmanaged_pr("someone/3", 3, [])
    contribute_remote.head(3, "s3")
    github = FakeGithub(contribute_remote.fake)
    serve(github, draft=True)
    github.bodies = {
        key.replace("repos/o/r/", "repos/octo/widgets/").replace("/7", "/99"): body
        for key, body in github.bodies.items()
    }
    monkeypatch.setattr(pr, "review_and_fix", lambda *_: True)
    monkeypatch.setattr(pr, "_require_pr_head", lambda *_: "abc")

    reviewed = pr._review_and_rebase(tmp_path, tmp_path, 99, "b", "origin", "main", "")

    assert reviewed is None
    assert (
        "#99: draft, auto-merge off, CI pass, labels none, not approved. "
        "Next: the author marks it ready"
    ) in capsys.readouterr().out
