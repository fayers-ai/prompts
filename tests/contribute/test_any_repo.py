"""Tests for contribute commands on a repo outside the configured tools."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from llm_prompts import cli
from llm_prompts.git import worktrees
from llm_prompts.github import contribute

TEMPLATE = "## What\n\n<!-- What changed. -->\n\n## Why\n\n<!-- Why it changed. -->\n"
REPO_ROOT = Path(__file__).parents[2]


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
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
    return repo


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
    with patch.object(contribute, "run_ready", side_effect=[1, 0]) as ready:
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
        patch.object(contribute, "_review_block", return_value=review_block),
        patch.object(contribute, "_review_limit_block", return_value=None),
        patch.object(contribute, "_open_pr", return_value=(7, False)) as open_pr,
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
def test_open_puts_each_closes_issue_under_issues(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with (
        patch("llm_prompts.github.api.base_repo", return_value=("o", "ci")),
        patch.object(contribute, "_review_block", return_value=None),
        patch.object(contribute, "_review_limit_block", return_value=None),
        patch.object(contribute, "_open_pr", return_value=(7, False)) as open_pr,
    ):
        argv = ("open", "--repo", "o/ci", "--why", "W.")
        assert cli_status(monkeypatch, *argv, "--closes", "12", "--closes", "13") == 0
    assert "## Issues\n\nCloses #12\nCloses #13\n" in open_pr.call_args.kwargs["body"]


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
        patch.object(contribute, "_review_block", return_value=None),
        patch.object(contribute, "_review_limit_block", return_value=None),
        patch.object(contribute, "_open_pr", return_value=(7, False)),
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
        patch.object(contribute, "update_targets", return_value=0) as update,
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
        patch.object(contribute, "_review_block", return_value=None),
        patch.object(contribute, "_review_limit_block", return_value=None),
        patch.object(contribute, "_open_pr", return_value=(7, False)) as open_pr,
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
        patch.object(contribute, "_review_block", return_value=None),
        patch.object(contribute, "_review_limit_block", return_value=None),
        patch.object(
            contribute, "open_pr", return_value="https://github.com/o/ci/pull/7"
        ) as open_pr,
    ):
        assert (
            cli_status(monkeypatch, "open", "--repo", "o/ci", "--why", "Stalls.") == 0
        )
    body = open_pr.call_args.args[4]
    assert "- fix(ci): keep the label" in body
    assert "## Why\n\nStalls." in body
