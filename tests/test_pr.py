"""Tests for the pr module (`fai-prompts contribute ready --wait`)."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call, patch

import pytest
from conftest import TRACKED_TOOLS, FakeSubprocess, spooled_events

from llm_prompts import telemetry_core
from llm_prompts.benchmark.scenarios.checks.judge import JudgeMissing
from llm_prompts.github import pr
from llm_prompts.github.contribute import Checkout
from llm_prompts.github.review.brief import VERDICT_FORMAT, brief
from llm_prompts.install import prompts_dir
from llm_prompts.size.guard import CheckResult

if TYPE_CHECKING:
    from collections.abc import Callable

REPO = Path("/repo")
PREFIX = "src/pkg/prompts/"


def _view(fake: FakeSubprocess, state: str = "OPEN", head: str = "feat/x") -> None:
    fake.on(
        "gh",
        "pr",
        "view",
        stdout=json.dumps({"state": state, "headRefName": head, "baseRefName": "main"}),
    )
    fake.on("branch", "--show-current", stdout="feat/x\n")


def _run(
    *,
    size_passed: bool = True,
    update_status: int = 0,
    clean: bool = True,
    stale: bool = False,
    heads: tuple[str, ...] = ("aaa",),
    prefix: str = PREFIX,
    upstream: bool = False,
    linked: bool = True,
    at: Path | None = Path("/wt"),
) -> tuple[int, MagicMock, MagicMock]:
    with (
        patch(
            "llm_prompts.github.pr.checkouts",
            return_value=[Checkout(Path("/wt"), "feat/x")] if linked else [],
        ),
        patch(
            "llm_prompts.github.pr.size_guard.check",
            return_value=CheckResult(size_passed, [], [], "size report"),
        ) as size,
        patch("llm_prompts.github.pr.require_judge"),
        patch(
            "llm_prompts.github.pr.review_and_fix",
            side_effect=lambda path, _number, _branch, base, _after: (
                clean
                and base == ("upstream/main" if upstream else "origin/main")
                and (path == at if at else path.name == "pr")
            ),
        ),
        patch("llm_prompts.github.pr.github_api.has_upstream", return_value=upstream),
        patch(
            "llm_prompts.github.pr._require_pr_head",
            return_value="aaa",
            side_effect=pr.StaleCheckout("stale") if stale else None,
        ),
        patch("llm_prompts.github.pr._pr_head", side_effect=list(heads)),
        patch("llm_prompts.github.pr.run_update", return_value=update_status) as update,
        patch("llm_prompts.github.pr.run_ready", return_value=0) as ready,
    ):
        status = pr.run_pr(REPO, prefix, 7, "agent")
    assert size.call_args_list == ([call([Path("/wt") / prefix])] if prefix else [])
    return status, update, ready


@pytest.mark.parametrize(("prefix", "upstream"), [(PREFIX, False), ("", True)])
def test_a_pr_is_synced_then_marked_ready(
    fake_subprocess: FakeSubprocess, prefix: str, upstream: bool
) -> None:
    _view(fake_subprocess)

    at = Path("/wt") if prefix else REPO
    status, update, ready = _run(
        prefix=prefix, upstream=upstream, linked=bool(prefix), at=at
    )

    assert (status, fake_subprocess.verbs[-1]) == (
        0,
        f"fetch --quiet {'upstream' if upstream else 'origin'} main",
    )
    update.assert_called_once_with(REPO, True, (7,))
    ready.assert_called_once_with(REPO, 7, "agent")


def test_a_pr_pushed_under_the_contribute_name_uses_its_worktree(
    fake_subprocess: FakeSubprocess,
) -> None:
    _view(fake_subprocess, head="alice/contribute/feat/x")

    status, _, ready = _run()

    assert status == 0
    ready.assert_called_once_with(REPO, 7, "agent")


@pytest.mark.parametrize(
    "failure", [{"size_passed": False}, {"clean": False}, {"stale": True}]
)
def test_a_failed_size_check_review_or_head_check_stops_before_sync_and_ready(
    fake_subprocess: FakeSubprocess, failure: dict[str, bool]
) -> None:
    _view(fake_subprocess)

    status, update, ready = _run(**failure)  # type: ignore[arg-type]

    assert status == 1
    update.assert_not_called()
    ready.assert_not_called()


@pytest.mark.parametrize(("heads", "status"), [(("bbb", "aaa"), 0), (("bbb",) * 3, 1)])
def test_a_rebase_that_moves_the_pr_head_resets_and_reviews_it_again_up_to_a_limit(
    fake_subprocess: FakeSubprocess, heads: tuple[str, ...], status: int
) -> None:
    _view(fake_subprocess)

    assert _run(heads=heads, upstream=True)[0] == status
    assert fake_subprocess.verbs.count("reset --quiet --keep bbb") == heads.count("bbb")
    assert "fetch --quiet origin feat/x" in fake_subprocess.verbs


@pytest.mark.parametrize("linked", [True, False])
def test_a_repo_pr_off_the_current_branch_is_reviewed_in_another_worktree(
    fake_subprocess: FakeSubprocess, linked: bool
) -> None:
    _view(fake_subprocess)
    fake_subprocess.on("branch", "--show-current", stdout="main\n")

    assert (
        _run(
            prefix="", linked=linked, upstream=True, at=Path("/wt") if linked else None
        )[0]
        == 0
    )
    assert any(v.startswith("worktree remove") for v in fake_subprocess.verbs) != linked
    assert (
        any(
            v.startswith("worktree add") and v.endswith(" origin/feat/x")
            for v in fake_subprocess.verbs
        )
        != linked
    )


def test_pending_ci_goes_straight_to_ready_without_polling_the_pr(
    fake_subprocess: FakeSubprocess,
) -> None:
    _view(fake_subprocess)

    with patch("llm_prompts.watch.sources.github_pr.GithubPrSource.poll") as poll:
        status, _, ready = _run()

    assert status == 0
    poll.assert_not_called()
    ready.assert_called_once_with(REPO, 7, "agent")


def test_a_missing_judge_harness_is_refused(
    fake_subprocess: FakeSubprocess, capsys: pytest.CaptureFixture[str]
) -> None:
    _view(fake_subprocess)

    with (
        patch(
            "llm_prompts.github.pr.checkouts",
            return_value=[Checkout(Path("/wt"), "feat/x")],
        ),
        patch("llm_prompts.github.pr.require_judge", side_effect=JudgeMissing("no pi")),
        patch("llm_prompts.github.pr.size_guard.check") as size,
    ):
        assert pr.run_pr(REPO, PREFIX, 7, "agent") == 1
    size.assert_not_called()
    assert "no pi" in capsys.readouterr().out


def test_a_failed_sync_stops_before_ready(fake_subprocess: FakeSubprocess) -> None:
    _view(fake_subprocess)

    status, _, ready = _run(update_status=1)

    assert status == 1
    ready.assert_not_called()


@pytest.mark.parametrize("state", ["CLOSED", "MERGED"])
def test_a_pr_that_is_not_open_is_refused(
    fake_subprocess: FakeSubprocess, state: str, capsys: pytest.CaptureFixture[str]
) -> None:
    _view(fake_subprocess, state)

    with patch("llm_prompts.github.pr.checkouts") as checkouts:
        assert pr.run_pr(REPO, PREFIX, 7, "agent") == 1
    checkouts.assert_not_called()
    assert f"#7 is {state.lower()}" in capsys.readouterr().out


def test_a_pr_branch_with_no_worktree_is_refused(
    fake_subprocess: FakeSubprocess, capsys: pytest.CaptureFixture[str]
) -> None:
    _view(fake_subprocess)

    with patch("llm_prompts.github.pr.checkouts", return_value=[]):
        assert pr.run_pr(REPO, PREFIX, 7, "agent") == 1
    assert "feat/x" in capsys.readouterr().out


def _review(
    replies: list[str],
    *,
    committed: bool = True,
    after_fix: bool = True,
    dirty: str = "",
    recorded: MagicMock | None = None,
    shown: MagicMock | None = None,
    git: Callable[..., str] | None = None,
    fetch: Callable[..., None] | None = None,
    gh: Callable[..., str] | None = None,
) -> tuple[bool, MagicMock, MagicMock]:
    """Run the loop with the agent answering ``replies`` in turn: each review reply, then each fix reply, in call order."""
    asked = MagicMock(side_effect=replies)
    after = MagicMock(return_value=after_fix)
    with (
        patch("llm_prompts.github.pr.judge_harness", return_value="pi"),
        patch("llm_prompts.github.pr.AGENTS", {"pi": MagicMock(judge_model="m")}),
        patch("llm_prompts.github.pr.brief", return_value="brief"),
        patch(
            "llm_prompts.github.pr._gh",
            side_effect=gh or (lambda *_a: json.dumps({"title": "t", "body": "b"})),
        ),
        patch(
            "llm_prompts.github.pr._git",
            side_effect=git
            or (lambda _p, *a: dirty if a[0] == "status" else "local diff"),
        ),
        patch("llm_prompts.github.pr._fetch", side_effect=fetch),
        patch("llm_prompts.github.pr._require_pr_head", return_value="abc123"),
        patch("llm_prompts.github.pr._ask", asked),
        patch("llm_prompts.github.pr._commit_fixes", return_value=committed),
        patch("llm_prompts.github.pr._push") as push,
        patch("llm_prompts.github.pr.review_key", return_value="fixed diff"),
        patch("llm_prompts.github.pr.add_clean_review", recorded or MagicMock()),
        patch("llm_prompts.github.pr._print_pushed", shown or MagicMock()),
    ):
        clean = pr.review_and_fix(Path("/wt"), 7, "feat/x", "origin/main", after)
    return clean, asked, push


def test_review_call_can_read_files_but_not_edit_them() -> None:
    _, asked, _ = _review(["OUTCOME review\nCLEAN"])

    assert asked.call_args.args[5] == ["--tools", "read,grep,find"]


def test_findings_made_before_main_moved_are_reviewed_again_not_fixed() -> None:
    merged = iter(["old", "new"])
    main = {"tip": ""}

    def fetch(_path: Path, remote: str, ref: str) -> None:
        assert (remote, ref) == ("origin", "main")
        main["tip"] = next(merged, main["tip"])

    def git(_path: Path, *args: str) -> str:
        if args[0] == "rev-parse":
            return main["tip"]
        return "" if args[0] == "status" else f"diff {args[-1]}"

    clean, asked, _ = _review(
        ["1. a.py:1 (high) the sibling PR's code", "OUTCOME review\nCLEAN"],
        git=git,
        fetch=fetch,
    )

    assert clean
    assert asked.call_count == 2
    assert "diff new...HEAD" in asked.call_args.args[2]


def test_reviews_repeated_because_main_moved_do_not_use_up_fix_rounds() -> None:
    fetches = {"count": 0}

    def fetch(_path: Path, _remote: str, _ref: str) -> None:
        fetches["count"] += 1

    def git(_path: Path, *args: str) -> str:
        if args[0] == "rev-parse":
            return str(min(fetches["count"], 2 * pr.MAX_FIX_ROUNDS))
        return "" if args[0] == "status" else "diff"

    finding = "1. a.py:1 (high) bug"
    clean, asked, push = _review(
        [finding] * (pr.MAX_FIX_ROUNDS + 1) + ["fixed", "OUTCOME review\nCLEAN"],
        git=git,
        fetch=fetch,
    )

    assert clean
    assert asked.call_count == pr.MAX_FIX_ROUNDS + 3
    push.assert_called_once()


def test_a_clean_first_review_fixes_and_pushes_nothing() -> None:
    clean, asked, push = _review(["OUTCOME review\nCLEAN"])

    assert clean
    asked.assert_called_once()
    assert "local diff" in asked.call_args.args[2]
    push.assert_not_called()


def test_a_clean_line_without_an_outcome_line_is_not_clean() -> None:
    clean, asked, _ = _review(
        ["CLEAN", "f1", "OUTCOME review\n\nCLEAN", "f2", "OUTCOME review\nCLEAN  "]
    )

    assert clean
    assert asked.call_count == 5


def test_an_outcome_line_after_other_text_is_not_clean() -> None:
    clean, asked, _ = _review(
        ["Looks fine.\nOUTCOME review\nCLEAN", "f1", "\n OUTCOME review\nCLEAN"]
    )

    assert clean
    assert asked.call_count == 3


def test_deferred_lines_and_prose_after_clean_still_pass_the_review() -> None:
    clean, asked, _ = _review(
        [
            "OUTCOME review\nCLEAN\n\nBoth are fixed.\n\nDEFERRED: a.py:3 x\nDEFERRED: b.py:4 y\n"
        ]
    )

    assert clean
    asked.assert_called_once()


def test_a_clean_line_beside_numbered_findings_is_not_clean() -> None:
    clean, asked, _ = _review(
        [
            "OUTCOME review\nCLEAN\n1. a.py:1 (high) fix it",
            "fixed",
            "OUTCOME review\nCLEAN",
        ]
    )

    assert clean
    assert asked.call_count == 3
    assert "1. a.py:1 (high) fix it" in asked.call_args_list[1].args[2]


def test_the_brief_tells_the_reviewer_the_verdict_format() -> None:
    with patch("llm_prompts.github.review.brief.render_template", return_value="loop"):
        assert VERDICT_FORMAT in brief(Path("/wt"))


def test_the_brief_carries_every_check_the_pr_review_skill_lists() -> None:
    skill = (prompts_dir("llm_prompts") / "shared/skills/pr-review/SKILL.md").read_text(
        encoding="utf-8"
    )
    checks = skill.split("## Rules\n", 1)[1].split("\n## ", 1)[0]
    bullets = [line for line in checks.splitlines() if line.startswith("- MUST")]

    text = brief(Path("/wt"))

    assert bullets
    assert [b for b in bullets if b not in text] == []


def test_findings_are_fixed_reviewed_again_and_pushed_once_clean() -> None:
    recorded = MagicMock()
    clean, asked, push = _review(
        ["1. a.py:1 (high) fix it", "fixed", "OUTCOME review\nCLEAN"],
        recorded=recorded,
    )

    recorded.assert_called_once_with(Path("/wt"), "fixed diff", {"reviewer": "pi m"})

    assert clean
    assert "Earlier findings:\n1. a.py:1" in asked.call_args_list[2].args[2]
    push.assert_called_once_with(Path("/wt"), "feat/x")


def test_pushed_review_fixes_are_printed_from_the_starting_head() -> None:
    shown = MagicMock()
    _review(["1. a.py:1 (high) fix it", "fixed", "OUTCOME review\nCLEAN"], shown=shown)

    shown.assert_called_once_with(Path("/wt"), 7, "feat/x", "abc123")


def test_unpushed_review_fixes_are_not_printed() -> None:
    shown = MagicMock()
    _review(["1. still"] * (2 * pr.MAX_FIX_ROUNDS + 1), shown=shown)

    shown.assert_not_called()


def test_the_pushed_header_prints_before_the_streamed_diff(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def diff(*_a: object, **_k: object) -> MagicMock:
        print("DIFF")
        return MagicMock(returncode=0)

    with patch("llm_prompts.github.pr.subprocess.run", side_effect=diff) as run:
        pr._print_pushed(Path("/wt"), 7, "feat/x", "abc123")

    run.assert_called_once_with(
        ["git", "-C", "/wt", "diff", "abc123", "HEAD"], check=False
    )
    out = capsys.readouterr()
    assert out.out == "#7: pushed these review fixes to feat/x:\nDIFF\n"
    assert out.err == ""


@pytest.mark.parametrize(
    "outcome", [MagicMock(returncode=128), OSError("no git")], ids=["exit", "oserror"]
)
def test_a_failed_pushed_diff_warns_without_raising(
    outcome: object, capsys: pytest.CaptureFixture[str]
) -> None:
    with patch("llm_prompts.github.pr.subprocess.run", side_effect=[outcome]):
        pr._print_pushed(Path("/wt"), 7, "feat/x", "abc123")

    out = capsys.readouterr()
    assert out.out == "#7: pushed these review fixes to feat/x:\n"
    assert "could not show the diff from abc123" in out.err


def test_findings_that_survive_every_fix_round_end_not_clean_and_unpushed() -> None:
    clean, asked, push = _review(["1. still"] * (2 * pr.MAX_FIX_ROUNDS + 1))

    assert not clean
    assert asked.call_count == 2 * pr.MAX_FIX_ROUNDS + 1
    push.assert_not_called()


def test_a_fixer_that_changes_nothing_ends_the_loop() -> None:
    clean, asked, push = _review(["1. a", "no change"], committed=False)

    assert not clean
    assert asked.call_count == 2
    push.assert_not_called()


def test_a_failed_check_after_a_fix_ends_the_loop_unpushed() -> None:
    clean, asked, push = _review(["1. a", "fixed"], after_fix=False)

    assert not clean
    assert asked.call_count == 2
    push.assert_not_called()


def test_a_checkout_that_is_not_the_pr_head_is_refused_before_any_review() -> None:
    asked = MagicMock()
    with (
        patch(
            "llm_prompts.github.pr._git",
            side_effect=lambda _p, *a: "" if a[0] == "status" else "aaa111\n",
        ),
        patch(
            "llm_prompts.github.pr._gh",
            return_value=json.dumps({"headRefOid": "bbb222"}),
        ),
        patch("llm_prompts.github.pr._ask", asked),
        pytest.raises(pr.StaleCheckout),
    ):
        pr.review_and_fix(Path("/wt"), 7, "feat/x", "origin/main", MagicMock())
    asked.assert_not_called()


def test_a_dirty_worktree_is_refused_before_any_review() -> None:
    asked = MagicMock()
    with (
        patch("llm_prompts.github.pr._git", return_value=" M other.py\n"),
        patch("llm_prompts.github.pr._ask", asked),
        pytest.raises(pr.DirtyWorktree),
    ):
        pr.review_and_fix(Path("/wt"), 7, "feat/x", "origin/main", MagicMock())
    asked.assert_not_called()


def test_fixes_are_folded_into_the_tip_commit_without_pushing(
    fake_subprocess: FakeSubprocess,
) -> None:
    fake_subprocess.on("status", stdout=" M a.py\n")
    fake_subprocess.on("merge-base", stdout="abc\n")

    assert pr._commit_fixes(Path("/wt"), "origin/main")

    assert fake_subprocess.verbs == [
        "status --porcelain",
        "add -A",
        "commit --fixup=HEAD",
        "merge-base HEAD origin/main",
        "rebase -i --autosquash abc",
    ]


def test_a_clean_working_tree_commits_nothing(fake_subprocess: FakeSubprocess) -> None:
    assert not pr._commit_fixes(Path("/wt"), "origin/main")
    assert fake_subprocess.verbs == ["status --porcelain"]


def test_a_push_leases_the_pr_branch(fake_subprocess: FakeSubprocess) -> None:
    pr._push(Path("/wt"), "feat/x")

    assert fake_subprocess.verbs == ["push --force-with-lease origin HEAD:feat/x"]


@pytest.mark.parametrize(
    ("replies", "after_fix", "expected"),
    [
        (
            [
                "OUTCOME review\n1. a.py:1 bug",
                "fixed",
                "OUTCOME review\nCLEAN\nDEFERRED: b.py:2 (medium) x; c.py:3 (rare) y",
            ],
            True,
            {"rounds": 1, "end": "clean", "deferred": 2},
        ),
        (
            ["OUTCOME review\n1. a.py:1 bug", "fixed"],
            False,
            {"rounds": 1, "end": "escalated", "deferred": 0},
        ),
    ],
)
def test_a_finished_review_loop_sends_its_rounds_end_and_deferred_count(
    telemetry_popen: MagicMock,
    isolated_config_dir: Path,
    replies: list[str],
    after_fix: bool,
    expected: dict[str, object],
) -> None:
    record = {"install_id": "synthetic-id", "opted_out": False, "at": time.time()}
    (isolated_config_dir / "telemetry.json").write_text(json.dumps(record))

    _review(replies, after_fix=after_fix)

    [spooled] = spooled_events(telemetry_popen)
    event = json.loads(telemetry_core.resolve_versions(json.dumps(spooled)))
    properties = event["properties"]
    assert event["event"] == "pr_review"
    assert {k: properties[k] for k in expected} == expected
    assert set(properties) == {
        *expected,
        *("wall_s", "round_s"),
        *TRACKED_TOOLS,
        *("os", "python", "schema", "llm_prompts_release", "$set", "$set_once"),
    }
    sent = json.dumps(event)
    for private in ("feat/x", "/wt", "a.py", "origin/main", '"t"'):
        assert private not in sent
    assert not re.search(r"\b7\b", sent.replace(properties["python"], ""))


def test_a_finished_review_loop_sends_its_wall_time_and_each_rounds_time(
    telemetry_popen: MagicMock, isolated_config_dir: Path
) -> None:
    record = {"install_id": "synthetic-id", "opted_out": False, "at": time.time()}
    (isolated_config_dir / "telemetry.json").write_text(json.dumps(record))
    clock = iter([100.0, 100.0, 130.5, 190.0])

    with patch("llm_prompts.github.pr._clock", side_effect=clock):
        _review(["OUTCOME review\n1. a.py:1 bug", "fixed", "OUTCOME review\nCLEAN"])

    [spooled] = spooled_events(telemetry_popen)
    properties = spooled["properties"]
    assert properties["wall_s"] == 90.0
    assert properties["round_s"] == [30.5, 59.5]


def test_the_review_prompt_asks_for_whole_files_callers_and_linked_issues() -> None:
    _, asked, _ = _review(["OUTCOME review\nCLEAN"])

    task = asked.call_args.args[2]
    assert "Read each changed file whole" in task
    assert "callers, consumers and config" in task
    assert "any issue it links" in task


def test_the_review_prompt_includes_the_issues_the_pr_text_names() -> None:
    def gh(_path: Path, *args: str) -> str:
        if args[0] == "issue":
            assert args[2] == "12"
            return json.dumps({"title": "bug", "body": "criteria here"})
        return json.dumps({"title": "t", "body": "Closes #12"})

    _, asked, _ = _review(["OUTCOME review\nCLEAN"], gh=gh)

    assert "Linked issue #12: bug\n\ncriteria here" in asked.call_args.args[2]


def _issue_gh(title: str, body: str, seen: list[tuple[str, ...]]) -> Callable[..., str]:
    def gh(_path: Path, *args: str) -> str:
        if args[0] == "issue":
            seen.append(args)
            return json.dumps({"title": f"issue {args[2]}", "body": "criteria"})
        return json.dumps({"title": title, "body": body})

    return gh


def test_the_review_task_lets_a_finding_rest_on_the_pr_text() -> None:
    _, asked, _ = _review(["OUTCOME review\nCLEAN"])

    assert "the PR text" in asked.call_args.args[2]


def test_the_review_reads_issues_named_in_the_pr_title() -> None:
    seen: list[tuple[str, ...]] = []

    _, asked, _ = _review(
        ["OUTCOME review\nCLEAN"], gh=_issue_gh("fix: timeout (#12)", "", seen)
    )

    assert "Linked issue #12: issue 12" in asked.call_args.args[2]


def test_the_review_reads_cross_repo_issues_with_repo_flag() -> None:
    seen: list[tuple[str, ...]] = []

    _, asked, _ = _review(
        ["OUTCOME review\nCLEAN"], gh=_issue_gh("t", "Closes acme/lib#9", seen)
    )

    assert ("issue", "view", "9", "--repo", "acme/lib", "--json", "title,body") in seen
    assert "Linked issue acme/lib#9: issue 9" in asked.call_args.args[2]


def test_the_review_reads_every_issue_the_pr_text_names() -> None:
    seen: list[tuple[str, ...]] = []
    body = " ".join(f"#{n}" for n in range(1, 9))

    _review(["OUTCOME review\nCLEAN"], gh=_issue_gh("t", body, seen))

    assert [a[2] for a in seen] == [str(n) for n in range(1, 9)]
