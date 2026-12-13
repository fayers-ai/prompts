"""Tests for ``contribute ready`` checking the PR's base branch."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest
from support.contribute_patch import patch_contribute, set_contribute

from llm_prompts.github import contribute

if TYPE_CHECKING:
    from pathlib import Path


pytestmark = pytest.mark.usefixtures("no_open_threads")


@pytest.fixture
def no_open_threads(monkeypatch: pytest.MonkeyPatch) -> None:
    set_contribute(monkeypatch, "thread_blockers", lambda _slug, _number: [])


def _fields(base: str) -> dict[str, str]:
    return {
        "ci": "pass",
        "auto_merge": "false",
        "labels": "",
        "conflicts": "false",
        "base": base,
        "default_branch": "main",
    }


@pytest.mark.real_io
def test_ready_refuses_a_pr_whose_base_is_not_the_default_branch(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    with (
        patch_contribute("GithubPrSource") as source,
        patch_contribute("_run_with_retries", side_effect=["other-pr-branch"]) as run,
    ):
        source.return_value.poll.return_value = _fields("refactor/module-layout")
        assert contribute.run_ready(tmp_path, 7, "human", "octo/widgets") == 1

    assert all(call.args[0][:3] != ["gh", "pr", "merge"] for call in run.call_args_list)
    out = capsys.readouterr().out
    assert "refactor/module-layout" in out
    assert "main" in out
    assert out.startswith("#7: not marked ready (")


@pytest.mark.real_io
def test_ready_accepts_a_pr_stacked_on_another_open_prs_head(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    with (
        patch_contribute("GithubPrSource") as source,
        patch("llm_prompts.github.api.merge_state", return_value="auto-merge on"),
        patch_contribute(
            "_run_with_retries",
            side_effect=[
                "feature-a\nrefactor/module-layout",
                "review:agent",
                "",
                "",
                "",
            ],
        ) as run,
    ):
        source.return_value.poll.return_value = _fields("refactor/module-layout")
        assert contribute.run_ready(tmp_path, 7, "agent", "octo/widgets") == 0

    assert run.call_args.args[0][:3] == ["gh", "pr", "merge"]
    assert capsys.readouterr().out == "#7: ready, auto-merge on\n"
