"""Tests for the issue-workflow opt-in that a contribute PR in a managed repo writes."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from llm_prompts.config.settings import configured_list
from llm_prompts.github.issue_opt_in import opt_in_issue_repos
from llm_prompts.tools.repos import OWNER, REPO_NAMES

MANAGED = [f"{OWNER}/{name}" for name in REPO_NAMES]


def _open(owner: str, name: str) -> None:
    with patch("llm_prompts.github.api.base_repo", return_value=(owner, name)):
        opt_in_issue_repos(Path())


@pytest.mark.parametrize(
    ("config", "repo", "expected"),
    [
        ("[update]\nauto = false\n", (OWNER, REPO_NAMES[0]), MANAGED),
        ("[work]\nissue_repos = []\n", (OWNER, REPO_NAMES[0]), []),
        ('[work]\nissue_repos = ["a/b"]\n', (OWNER, REPO_NAMES[0]), ["a/b"]),
        ("[update]\nauto = false\n", ("someone", "else"), []),
    ],
)
def test_a_managed_repo_pr_opts_into_the_issue_workflow_unless_set(
    isolated_config_dir: Path,
    config: str,
    repo: tuple[str, str],
    expected: list[str],
) -> None:
    path = isolated_config_dir / "config.toml"
    path.write_text(config, encoding="utf-8")

    _open(*repo)

    assert configured_list("work.issue_repos") == expected
    assert path.read_text(encoding="utf-8").startswith(config)
