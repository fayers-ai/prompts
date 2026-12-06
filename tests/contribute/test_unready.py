"""Tests for contribute ready --undo, which takes a PR out of the merge queue."""

from __future__ import annotations

import json
import sys
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import pytest

from llm_prompts import cli
from llm_prompts.github import unready

if TYPE_CHECKING:
    from pathlib import Path

    from conftest import FakeSubprocess

READY = "pr ready 7 --repo octo/widgets --undo"
DISABLE = "pr merge 7 --repo octo/widgets --disable-auto"


def _unready(
    fake_subprocess: FakeSubprocess, tmp_path: Path, **pr: Any
) -> tuple[int, list[str]]:
    state = {"id": "PR_7", "isDraft": False, "autoMergeRequest": None} | pr
    state.setdefault("mergeQueueEntry", None)
    fake_subprocess.on(
        "gh",
        "api",
        "graphql",
        stdout=json.dumps({"data": {"repository": {"pullRequest": state}}}),
    )
    status = unready.run_unready(tmp_path, 7, "octo/widgets")
    return status, [
        "dequeue"
        if "dequeuePullRequest" in " ".join(argv)
        else "query"
        if "pullRequest(number" in " ".join(argv)
        else " ".join(argv[1:])
        for argv in fake_subprocess.commands[1:]
    ]


@pytest.mark.parametrize(
    ("pr", "steps"),
    [
        (
            {"mergeQueueEntry": {"id": "q"}},
            ["dequeue", READY],
        ),
        (
            {"autoMergeRequest": {"enabledAt": "t"}},
            [DISABLE, "query", READY],
        ),
        (
            {"autoMergeRequest": {"enabledAt": "t"}, "mergeQueueEntry": {"id": "q"}},
            [DISABLE, "query", "dequeue", READY],
        ),
        ({"isDraft": True}, []),
    ],
)
def test_unready_undoes_only_the_steps_that_apply(
    fake_subprocess: FakeSubprocess,
    tmp_path: Path,
    pr: dict[str, Any],
    steps: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    status, ran = _unready(fake_subprocess, tmp_path, **pr)
    assert (status, ran) == (0, steps)
    assert (
        "#7: draft, out of the merge queue, auto-merge off" in capsys.readouterr().out
    )


def test_unready_reports_a_failed_step(
    fake_subprocess: FakeSubprocess,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake_subprocess.on("gh", "pr", "ready", returncode=1, stderr="boom\n")
    status, _ = _unready(fake_subprocess, tmp_path)
    assert status == 1
    assert "#7: not unready (boom)" in capsys.readouterr().out


@pytest.mark.parametrize("command", [["ready", "--undo"], ["unready"]])
@pytest.mark.parametrize(
    ("target", "slug"), [(["--tool", "tool-a"], None), (["--repo", "o/ci"], "o/ci")]
)
def test_the_cli_reaches_run_unready(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: list[str],
    target: list[str],
    slug: str | None,
) -> None:
    monkeypatch.setattr(
        sys, "argv", ["llm-prompts", "contribute", *command, "3", *target]
    )
    monkeypatch.chdir(tmp_path)
    with (
        patch("llm_prompts.cli._contribute_target", return_value=(tmp_path, "")),
        patch.object(unready, "run_unready", return_value=0) as run,
    ):
        assert cli.main() == 0
    run.assert_called_once_with(tmp_path, 3, slug)


@pytest.mark.parametrize(
    ("target", "message"),
    [
        ([], "ready requires --tool NAME or --repo OWNER/NAME."),
        (
            ["--tool", "tool-a", "--repo", "o/ci"],
            "ready takes --tool NAME or --repo OWNER/NAME, not both.",
        ),
        (["--tool", "tool-a", "--wait"], "--wait and --undo cannot be combined."),
    ],
)
def test_the_cli_needs_one_tool_or_repo(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    target: list[str],
    message: str,
) -> None:
    monkeypatch.setattr(
        sys, "argv", ["llm-prompts", "contribute", "ready", "3", "--undo", *target]
    )
    with pytest.raises(SystemExit):
        cli.main()
    assert message in capsys.readouterr().err
