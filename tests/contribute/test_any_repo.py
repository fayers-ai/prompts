"""Tests for contribute commands on a repo outside the configured tools."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest
from cline_hooks.core.plugin import HookResult

from support.contribute_patch import patch_contribute
from llm_prompts import cli
from llm_prompts.git import worktrees
from llm_prompts.github import contribute
from llm_prompts.github.contribute.update import ready_body_problem
from llm_prompts.tools import repos

TEMPLATE = "## What\n\n<!-- What changed. -->\n\n## Why\n\n<!-- Why it changed. -->\n"
REPO_ROOT = Path(__file__).parents[2]


if TYPE_CHECKING:
    from collections.abc import Iterator


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Return a checkout on branch ``fix`` one commit over ``origin/main``, which holds the PR template."""
    remote, repo = tmp_path / "remote.git", tmp_path / "ci"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(remote)], check=True)
    subprocess.run(["git", "clone", "-q", str(remote), str(repo)], check=True)
    _git(repo, "config", "user.email", "a@b.c")
    _git(repo, "config", "user.name", "a")
    (repo / ".github/scripts").mkdir(parents=True)
    (repo / ".github/PULL_REQUEST_TEMPLATE.md").write_text(TEMPLATE)
    for path in (".github/pr-body.json", ".github/scripts/pr-body.js"):
        (repo / path).write_text((REPO_ROOT / path).read_text())
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "init")
    _git(repo, "push", "-q", "origin", "main")
    _git(repo, "switch", "-qc", "fix")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "fix(ci): keep the label")
    monkeypatch.chdir(repo)
    # Treat the branch as having no PR, so ``open`` does not call GitHub.
    with patch("llm_prompts.guards.pr.undraft.undraft_branch", return_value=None):
        yield repo


def _run(monkeypatch: pytest.MonkeyPatch, *argv: str) -> int | None:
    monkeypatch.setattr(sys, "argv", ["llm-prompts", "contribute", *argv])
    return cli.main()


def test_ready_rejects_a_repo_that_is_not_owner_slash_name(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        _run(monkeypatch, "ready", "3", "--repo", "ci", "--tier", "agent")
    assert exit_info.value.code == 2
    assert "'ci' is not OWNER/NAME" in capsys.readouterr().err


def test_ready_handles_each_number_and_fails_if_any_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    with patch_contribute("run_ready", side_effect=[1, 0]) as ready:
        assert (
            _run(monkeypatch, "ready", "1", "2", "--repo", "o/ci", "--tier", "agent")
            == 1
        )
    assert [call.args[1] for call in ready.call_args_list] == [1, 2]


def test_unready_handles_later_numbers_after_a_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    with patch("llm_prompts.github.unready.run_unready", side_effect=[1, 0]) as unready:
        assert _run(monkeypatch, "ready", "1", "2", "--repo", "o/ci", "--undo") == 1
    assert [call.args[1] for call in unready.call_args_list] == [1, 2]


@pytest.mark.real_io
@pytest.mark.parametrize(
    ("repo", "review_block", "pushed"),
    [
        ("o/ci", None, True),
        ("o/ci", "no clean review", False),
        ("o/other", None, False),
    ],
)
def test_open_pushes_the_branch_and_opens_its_draft_only_past_the_gates(
    checkout: Path,
    monkeypatch: pytest.MonkeyPatch,
    repo: str,
    review_block: str | None,
    pushed: bool,
) -> None:
    with (
        patch("llm_prompts.github.api.base_repo", return_value=("o", "ci")),
        patch_contribute("_review_block", return_value=review_block),
        patch_contribute("_review_limit_block", return_value=None),
        patch_contribute("_open_pr", return_value=(7, False)) as open_pr,
    ):
        status = cli_status(monkeypatch, "open", "--repo", repo, "--why", "Stalls.")
    assert (status == 0) == pushed
    assert bool(_git(checkout, "ls-remote", "origin", "fix")) == pushed
    assert open_pr.called == pushed
    if pushed:
        base, branch, owner, title, commits = open_pr.call_args.args[1:6]
        assert (base, branch, owner, title) == (
            "origin/main",
            "fix",
            "",
            "fix(ci): keep the label",
        )
        assert [commit.subject for commit in commits] == [title]
        assert "## Why\n\nStalls." in open_pr.call_args.kwargs["body"]


@pytest.mark.real_io
@pytest.mark.parametrize(
    ("result", "status"),
    [
        (
            HookResult(
                notes=[
                    "Before the push, made PR #7 a draft. Ready it again with contribute ready."
                ]
            ),
            0,
        ),
        (HookResult(block="Not pushed: PR #7 stays ready."), 1),
    ],
)
def test_open_makes_a_ready_pr_a_draft_before_it_pushes(
    checkout: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    result: HookResult,
    status: int,
) -> None:
    with (
        patch("llm_prompts.github.api.base_repo", return_value=("o", "ci")),
        patch("llm_prompts.guards.pr.undraft.undraft_branch", return_value=result),
        patch_contribute("_review_block", return_value=None),
        patch_contribute("_review_limit_block", return_value=None),
        patch_contribute("_open_pr", return_value=(7, True)),
    ):
        assert (
            cli_status(monkeypatch, "open", "--repo", "o/ci", "--why", "W.") == status
        )
    out = capsys.readouterr()
    shown = result.notes[0] if result.notes else result.block
    assert shown
    assert shown in out.out + out.err
    assert bool(_git(checkout, "ls-remote", "origin", "fix")) == (status == 0)


@pytest.mark.real_io
def test_open_puts_each_closes_issue_under_issues(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with (
        patch("llm_prompts.github.api.base_repo", return_value=("o", "ci")),
        patch_contribute("_review_block", return_value=None),
        patch_contribute("_review_limit_block", return_value=None),
        patch_contribute("_open_pr", return_value=(7, False)) as open_pr,
    ):
        argv = ("open", "--repo", "o/ci", "--why", "W.")
        assert cli_status(monkeypatch, *argv, "--closes", "12", "--closes", "13") == 0
    assert "## Issues\n\nCloses #12\nCloses #13\n" in open_pr.call_args.kwargs["body"]


@pytest.mark.real_io
def test_open_accepts_a_cross_repo_closes_issue(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with (
        patch("llm_prompts.github.api.base_repo", return_value=("o", "ci")),
        patch_contribute("_review_block", return_value=None),
        patch_contribute("_review_limit_block", return_value=None),
        patch_contribute("_open_pr", return_value=(7, False)) as open_pr,
    ):
        argv = ("open", "--repo", "o/ci", "--why", "W.")
        assert (
            cli_status(
                monkeypatch,
                *argv,
                "--closes",
                "a/b#5",
                "--closes",
                "#6",
                "--closes",
                "7",
            )
            == 0
        )
    assert (
        "## Issues\n\nCloses a/b#5\nCloses #6\nCloses #7\n"
        in open_pr.call_args.kwargs["body"]
    )


@pytest.mark.real_io
def test_sync_knows_a_branch_opened_with_open(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(worktrees.RECORD_ENV, str(tmp_path / "record.json"))
    _git(checkout, "worktree", "add", "-q", str(tmp_path / "wt"), "-b", "wt")
    monkeypatch.chdir(tmp_path / "wt")
    _git(tmp_path / "wt", "commit", "-q", "--allow-empty", "-m", "fix: wt")
    with (
        patch("llm_prompts.github.api.base_repo", return_value=("o", "ci")),
        patch_contribute("_review_block", return_value=None),
        patch_contribute("_review_limit_block", return_value=None),
        patch_contribute("_open_pr", return_value=(7, False)),
    ):
        assert cli_status(monkeypatch, "open", "--repo", "o/ci", "--why", "W.") == 0
    options = contribute.SyncOptions(only="wt", title=("wt", "New title"))
    assert contribute.sync_targets([("ci", checkout, "")], "me", options) == 0
    (entry,) = worktrees.load_entries(tmp_path / "record.json")
    assert (entry.branch, entry.pr, entry.title) == ("wt", 7, "New title")


def cli_status(monkeypatch: pytest.MonkeyPatch, *argv: str) -> int | str | None:
    try:
        return _run(monkeypatch, *argv)
    except SystemExit as exit_:
        return exit_.code


def test_update_with_repo_updates_the_checkout_here(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    with (
        patch("llm_prompts.github.api.base_repo", return_value=("o", "ci")),
        patch_contribute("update_targets", return_value=0) as update,
    ):
        assert _run(monkeypatch, "update", "--repo", "o/ci", "--pr", "4") == 0
    assert update.call_args.args[0] == [("o/ci", tmp_path, "")]


@pytest.mark.real_io
@pytest.mark.parametrize(("why", "opened"), [("Stalls.", True), ("", False)])
def test_open_checks_the_body_against_the_template_when_the_base_has_no_body_checker(
    checkout: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    why: str,
    opened: bool,
) -> None:
    _git(checkout, "switch", "-q", "main")
    _git(checkout, "rm", "-rq", ".github/pr-body.json", ".github/scripts")
    _git(checkout, "commit", "-qm", "drop the body checker")
    _git(checkout, "push", "-q", "origin", "main")
    _git(checkout, "switch", "-q", "fix")
    _git(checkout, "rebase", "-q", "main")
    with (
        patch("llm_prompts.github.api.base_repo", return_value=("o", "ci")),
        patch_contribute("_review_block", return_value=None),
        patch_contribute("_review_limit_block", return_value=None),
        patch_contribute("_open_pr", return_value=(7, False)) as open_pr,
    ):
        status = cli_status(monkeypatch, "open", "--repo", "o/ci", "--why", why)
    assert (status == 0, open_pr.called) == (opened, opened)
    if not opened:
        assert "open: section Why is empty" in capsys.readouterr().err


@pytest.mark.real_io
def test_open_uses_the_built_body_when_the_base_has_no_pr_template(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _git(checkout, "switch", "-q", "main")
    _git(checkout, "rm", "-rq", ".github")
    _git(checkout, "commit", "-qm", "drop the PR files")
    _git(checkout, "push", "-q", "origin", "main")
    _git(checkout, "switch", "-q", "fix")
    _git(checkout, "rebase", "-q", "main")
    with (
        patch("llm_prompts.github.api.base_repo", return_value=("o", "ci")),
        patch_contribute("_review_block", return_value=None),
        patch_contribute("_review_limit_block", return_value=None),
        patch_contribute(
            "open_pr", return_value="https://github.com/o/ci/pull/7"
        ) as open_pr,
    ):
        assert (
            cli_status(monkeypatch, "open", "--repo", "o/ci", "--why", "Stalls.") == 0
        )
    body = open_pr.call_args.args[4]
    assert "- fix(ci): keep the label" in body
    assert "## Why\n\nStalls." in body


@pytest.mark.real_io
@pytest.mark.parametrize(
    "dropped",
    [[".github"], [".github/PULL_REQUEST_TEMPLATE.md"], [".github/pr-body.json"]],
)
@pytest.mark.parametrize(
    ("why", "problem"), [("Stalls.", ""), ("", "section Why is empty")]
)
def test_ready_checks_the_body_against_the_pr_head_when_the_base_lacks_pr_files(
    checkout: Path, why: str, problem: str, dropped: list[str]
) -> None:
    _git(checkout, "switch", "-q", "main")
    _git(checkout, "rm", "-rq", *dropped)
    _git(checkout, "commit", "-qm", "drop the PR files")
    _git(checkout, "push", "-q", "origin", "main")
    _git(checkout, "switch", "-q", "fix")
    _git(checkout, "rebase", "-q", "main")
    _git(checkout, "checkout", "main~1", "--", *dropped)
    _git(checkout, "commit", "-qm", "chore: add the PR files")

    def gh(argv: list[str], _cwd: Path) -> str:
        if argv[:3] == ["gh", "pr", "view"]:
            return {"body": f"## What\n\nx\n\n## Why\n\n{why}\n", "headRefOid": "fix"}[
                argv[argv.index("--json") + 1]
            ]
        path = argv[-1].split("/contents/")[1].split("?")[0]
        return _git(checkout, "show", f"fix:{path}")

    with patch("llm_prompts.github.contribute.update._run_with_retries", gh):
        result = ready_body_problem(checkout, "o", "ci", 7)
    assert (problem in result) if problem else result == ""


@pytest.mark.real_io
@pytest.mark.parametrize(
    ("why", "problem"), [("Stalls.", ""), ("", "section Why is empty")]
)
def test_ready_checks_the_body_against_the_ci_repo_when_neither_base_nor_head_has_pr_files(
    checkout: Path, why: str, problem: str
) -> None:
    _git(checkout, "switch", "-q", "main")
    _git(checkout, "rm", "-rq", ".github")
    _git(checkout, "commit", "-qm", "drop the PR files")
    _git(checkout, "push", "-q", "origin", "main")
    _git(checkout, "switch", "-q", "fix")
    _git(checkout, "rebase", "-q", "main")

    def gh(argv: list[str], _cwd: Path) -> str:
        if argv[:3] == ["gh", "pr", "view"]:
            return {"body": f"## What\n\nx\n\n## Why\n\n{why}\n", "headRefOid": "fix"}[
                argv[argv.index("--json") + 1]
            ]
        if not argv[-1].startswith(f"repos/{repos.CI_REPO}/contents/"):
            raise subprocess.CalledProcessError(1, argv)
        return _git(checkout, "show", f"main~1:{argv[-1].split('/contents/')[1]}")

    with patch("llm_prompts.github.contribute.update._run_with_retries", gh):
        result = ready_body_problem(checkout, "o", "ci", 7)
    assert (problem in result) if problem else result == ""


@pytest.mark.real_io
def test_ready_checks_the_body_against_the_owner_github_repo_when_the_ci_repo_lacks_pr_files(
    checkout: Path,
) -> None:
    _git(checkout, "switch", "-q", "main")
    _git(checkout, "rm", "-rq", ".github")
    _git(checkout, "commit", "-qm", "drop the PR files")
    _git(checkout, "push", "-q", "origin", "main")
    _git(checkout, "switch", "-q", "fix")
    _git(checkout, "rebase", "-q", "main")

    def gh(argv: list[str], _cwd: Path) -> str:
        if argv[:3] == ["gh", "pr", "view"]:
            return {"body": "## What\n\nx\n\n## Why\n\n\n", "headRefOid": "fix"}[
                argv[argv.index("--json") + 1]
            ]
        if not argv[-1].startswith("repos/o/.github/contents/"):
            raise subprocess.CalledProcessError(1, argv)
        return _git(checkout, "show", f"main~1:{argv[-1].split('/contents/')[1]}")

    with patch("llm_prompts.github.contribute.update._run_with_retries", gh):
        result = ready_body_problem(checkout, "o", "ci", 7)
    assert "section Why is empty" in result


@pytest.mark.real_io
def test_ready_finds_the_template_in_docs_in_any_letter_case(
    checkout: Path,
) -> None:
    _git(checkout, "switch", "-q", "main")
    _git(checkout, "rm", "-rq", ".github")
    _git(checkout, "commit", "-qm", "drop the PR files")
    _git(checkout, "push", "-q", "origin", "main")
    _git(checkout, "switch", "-q", "fix")
    _git(checkout, "rebase", "-q", "main")

    template = _git(checkout, "show", "main~1:.github/PULL_REQUEST_TEMPLATE.md")

    def gh(argv: list[str], _cwd: Path) -> str:
        if argv[:3] == ["gh", "pr", "view"]:
            return {"body": "## What\n\nx\n\n## Why\n\n\n", "headRefOid": "fix"}[
                argv[argv.index("--json") + 1]
            ]
        if argv[-1] == "repos/o/.github/contents/docs":
            return "docs/pull_request_template.md\ndocs/other.md\n"
        if argv[-1] == "repos/o/.github/contents/docs/pull_request_template.md":
            return template
        if argv[-1].startswith("repos/o/.github/contents/.github/"):
            path = argv[-1].split("/contents/")[1]
            if "PULL_REQUEST_TEMPLATE" not in path:
                return _git(checkout, "show", f"main~1:{path}")
        raise subprocess.CalledProcessError(1, argv)

    with patch("llm_prompts.github.contribute.update._run_with_retries", gh):
        result = ready_body_problem(checkout, "o", "ci", 7)
    assert "section Why is empty" in result


@pytest.mark.real_io
def test_ready_refusal_names_the_owner_github_repo(checkout: Path) -> None:
    _git(checkout, "switch", "-q", "main")
    _git(checkout, "rm", "-rq", ".github")
    _git(checkout, "commit", "-qm", "drop the PR files")
    _git(checkout, "push", "-q", "origin", "main")
    _git(checkout, "switch", "-q", "fix")
    _git(checkout, "rebase", "-q", "main")

    def gh(argv: list[str], _cwd: Path) -> str:
        if argv[:3] == ["gh", "pr", "view"]:
            return {"body": "x", "headRefOid": "fix"}[argv[argv.index("--json") + 1]]
        raise subprocess.CalledProcessError(1, argv)

    with patch("llm_prompts.github.contribute.update._run_with_retries", gh):
        result = ready_body_problem(checkout, "acme", "ci", 7)
    assert "acme/.github" in result


@pytest.mark.real_io
@pytest.mark.parametrize(
    ("target", "error", "expected"),
    [
        (
            "base_ref",
            subprocess.CalledProcessError(
                128,
                ["git", "symbolic-ref", "refs/remotes/origin/HEAD"],
                stderr="fatal: not a symbolic ref\nhint",
            ),
            "git symbolic-ref refs/remotes/origin/HEAD failed: fatal: not a symbolic ref",
        ),
        (
            "check_pr_body",
            PermissionError("no space left"),
            "PR body check could not run: no space left",
        ),
    ],
)
def test_ready_names_a_failure_that_is_not_a_missing_template(
    checkout: Path, target: str, error: Exception, expected: str
) -> None:
    def gh(argv: list[str], _cwd: Path) -> str:
        return {"body": "x", "headRefOid": "fix"}[argv[argv.index("--json") + 1]]

    with (
        patch("llm_prompts.github.contribute.update._run_with_retries", gh),
        patch(f"llm_prompts.github.contribute.update.{target}", side_effect=error),
    ):
        result = ready_body_problem(checkout, "o", "ci", 7)
    assert result == expected
