"""Tests for ``contribute ready`` refusing a PR while the merge queue is full."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest
from support.contribute_patch import patch_contribute

from llm_prompts.github import contribute
from llm_prompts.guards.review_limit import GH_FAILURES
from llm_prompts.guards.review_total import queue_block

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.real_io
@pytest.mark.parametrize("block", ["3 PRs are queued", None])
def test_ready_refuses_a_pr_while_the_merge_queue_is_full(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, block: str | None
) -> None:
    with (
        patch_contribute("GithubPrSource") as source,
        patch_contribute("ready_body_problem", return_value="stop"),
        patch_contribute("queue_block", return_value=block),
    ):
        source.return_value.poll.return_value = {"merged": "false"}
        assert contribute.run_ready(tmp_path, 7, "human", "octo/widgets") == 1
    out = capsys.readouterr().out
    assert (block in out) if block else ("(stop)" in out)


@pytest.mark.parametrize(
    ("rows", "number", "blocked"),
    [
        ("5\n6\n7", 6, False),
        ("5\n6\n7", 9, True),
        ("5\n6\n7\n8\n9", 6, False),
        ("5\n6\n7\n8\n9", 10, True),
    ],
)
def test_a_queued_pr_reuses_its_slot_under_the_cap(
    isolated_config_dir: Path, rows: str, number: int, blocked: bool
) -> None:
    (isolated_config_dir / "config.toml").write_text("[reviews]\nmax_queued = 3\n")
    with patch("llm_prompts.guards.review_limit._gh", return_value=rows):
        block = queue_block("octo/widgets", ".", brief=True, number=number)
    assert bool(block) is blocked


@pytest.mark.real_io
def test_ready_reports_a_failed_queue_lookup(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, isolated_config_dir: Path
) -> None:
    (isolated_config_dir / "config.toml").write_text("[reviews]\nmax_queued = 3\n")

    def fail(*_args: object, **_kw: object) -> None:
        GH_FAILURES.append("HTTP 502")

    with (
        patch_contribute("GithubPrSource") as source,
        patch_contribute("ready_body_problem", return_value="stop"),
        patch("llm_prompts.guards.review_limit._gh", side_effect=fail),
    ):
        source.return_value.poll.return_value = {"merged": "false"}
        assert contribute.run_ready(tmp_path, 7, "human", "octo/widgets") == 1
    assert "HTTP 502" in capsys.readouterr().err
