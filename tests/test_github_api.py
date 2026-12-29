"""Tests for reading a git remote's host, owner and name."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from llm_prompts.github import api as github_api

if TYPE_CHECKING:
    from pathlib import Path

    from conftest import FakeSubprocess


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/octo/widgets.git",
        "https://github.com/octo/widgets",
        "ssh://git@github.com/octo/widgets.git",
        "git@github.com:octo/widgets.git",
    ],
)
def test_parses_owner_and_name(url: str) -> None:
    assert github_api.parse_remote(url) == ("github.com", "octo", "widgets")


def test_prefers_upstream_over_origin(
    fake_subprocess: FakeSubprocess, tmp_path: Path
) -> None:
    fake_subprocess.on(
        "remote", "get-url", "upstream", stdout="git@github.com:octo/widgets.git\n"
    )
    fake_subprocess.on(
        "remote", "get-url", "origin", stdout="git@github.com:fork/widgets.git\n"
    )

    assert github_api.base_remote_url(tmp_path) == "git@github.com:octo/widgets.git"


def test_falls_back_to_origin_without_an_upstream(
    fake_subprocess: FakeSubprocess, tmp_path: Path
) -> None:
    fake_subprocess.on("remote", "get-url", "upstream", returncode=2)
    fake_subprocess.on(
        "remote", "get-url", "origin", stdout="git@github.com:fork/widgets.git\n"
    )

    assert github_api.base_remote_url(tmp_path) == "git@github.com:fork/widgets.git"
