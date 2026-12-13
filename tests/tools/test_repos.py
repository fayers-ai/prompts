"""Tests for the repo registry reader."""

from llm_prompts.tools import repos


def test_a_library_repo_is_not_a_tool() -> None:
    registry = {
        "repos": [
            {"repo": "prompts", "package": "llm-prompts"},
            {"repo": "core", "package": "fai-core"},
        ]
    }

    assert repos.tool_packages(registry) == ("llm-prompts",)
