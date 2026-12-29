"""CLI binaries, headless flags and tool names come from core CLI facts."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

from fai_core import ToolRole
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest

from llm_prompts.github import pr
from llm_prompts.pi import models as pi_models

if TYPE_CHECKING:
    from collections.abc import Iterator

    from conftest import FakeSubprocess


@pytest.fixture
def _fresh_catalogue() -> Iterator[None]:
    pi_models.catalogue.cache_clear()
    yield
    pi_models.catalogue.cache_clear()


def _review(harness: type[Pi | ClaudeCode]) -> MagicMock:
    """Run review, fix and re-review as `harness`, returning the agent mock."""
    asked = MagicMock(
        side_effect=["1. a.py:1 (high) fix it", "fixed", "OUTCOME review\nCLEAN"]
    )
    with (
        patch("llm_prompts.github.pr.judge_harness", return_value=harness.cli().binary),
        patch(
            "llm_prompts.github.pr.AGENTS",
            {harness.cli().binary: MagicMock(judge_model="m")},
        ),
        patch("llm_prompts.github.pr.brief", return_value="brief"),
        patch("llm_prompts.github.pr._gh", return_value='{"title": "t", "body": "b"}'),
        patch(
            "llm_prompts.github.pr._git",
            side_effect=lambda _p, *a: "" if a[0] == "status" else "diff",
        ),
        patch("llm_prompts.github.pr._fetch"),
        patch("llm_prompts.github.pr._require_pr_head", return_value="abc123"),
        patch("llm_prompts.github.pr._ask", asked),
        patch("llm_prompts.github.pr._commit_fixes", return_value=True),
        patch("llm_prompts.github.pr._push"),
        patch("llm_prompts.github.pr.review_key", return_value="fixed diff"),
        patch("llm_prompts.github.pr.add_clean_review"),
        patch("llm_prompts.github.pr._print_pushed"),
    ):
        pr.review_and_fix(Path("/wt"), 7, "feat/x", "origin/main", lambda: True)
    return asked


def test_reviewer_tools_are_the_native_names_of_the_read_roles() -> None:
    names = [
        Pi.native_tools[role]
        for role in (ToolRole.READ, ToolRole.SEARCH, ToolRole.FIND)
    ]

    assert _review(Pi).call_args_list[0].args[5] == [
        Pi.cli().tools_flag,
        ",".join(names),
    ]


def test_fixer_runs_with_the_headless_flags_of_the_cli_facts() -> None:
    tools = _review(ClaudeCode).call_args_list[1].args[5]

    assert tools[-len(ClaudeCode.cli().headless_flags) :] == list(
        ClaudeCode.cli().headless_flags
    )


@pytest.mark.usefixtures("_fresh_catalogue")
def test_pi_catalogue_maps_each_listed_model_to_itself(
    fake_subprocess: FakeSubprocess,
) -> None:
    fake_subprocess.on_match(
        lambda argv: argv[1:] == list(Pi.cli().list_models),
        stdout="provider model\nanthropic claude-x\n",
    )
    with patch("llm_prompts.pi.models.shutil.which", return_value=f"/bin/{Pi.name}"):
        assert pi_models.catalogue() == {"anthropic/claude-x": "anthropic/claude-x"}


@pytest.mark.usefixtures("_fresh_catalogue")
def test_pi_catalogue_is_empty_without_the_cli_binary() -> None:
    with patch("llm_prompts.pi.models.shutil.which", return_value=None):
        assert pi_models.catalogue() == {}
