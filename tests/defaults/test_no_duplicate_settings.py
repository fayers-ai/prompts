"""A fact about a repo lives in one setting, so no second list of repos comes back."""

from __future__ import annotations

from pathlib import Path
import re

import llm_prompts
from llm_prompts.config.settings import SETTINGS, Setting

_SRC = Path(llm_prompts.__file__).parent
_DOCS = _SRC.parent.parent / "docs"

RETIRED = {
    "work.tracked_projects": "work.own_repos",
    "work.issue_repos": "work.own_repos",
    "work.afk_max_in_flight": "work.max_in_flight",
}
"""Each retired setting, with the setting that now holds its fact."""

REPO_SETTINGS = {
    "work.own_repos": (
        "the repos agents may write to without asking, whose work needs a linked issue"
    ),
    "reviews.total_repos": "the repos whose open PRs count toward the total limit",
    "work.issue_sources": "the repos whose issues a lead session follows",
    "work.own_repos_guard": "whether the shell guard enforces own_repos",
    "work.comment_prefix_repos": "the repos whose comments the guard prefixes",
}
"""Each setting about repos, projects or owners, with the one fact it holds."""


def _names(key: str) -> str:
    """Return the snake and camel case forms of ``key``'s name."""
    name = key.split(".")[1]
    return rf"\b{name}\b|\b{re.sub(r'_(.)', lambda m: m[1].upper(), name)}\b"


_RETIRED_NAMES = re.compile("|".join(_names(key) for key in RETIRED))
_MIGRATIONS = {
    _SRC / "config" / "migrate_own_repos.py",
    _SRC / "config" / "migrate" / "afk_ask_limit.py",
}


def unlisted_repo_settings(settings: tuple[Setting, ...]) -> list[str]:
    """Return each repo, project or owner setting missing from ``REPO_SETTINGS``."""
    keys = [f"{s.table}.{s.key}" for s in settings]
    return [
        key
        for key in keys
        if re.search(r"repo|project|owner|org", key) and key not in REPO_SETTINGS
    ]


def test_each_repo_setting_holds_a_listed_fact() -> None:
    assert unlisted_repo_settings(SETTINGS) == []


def test_a_new_list_of_repos_is_reported() -> None:
    duplicate = Setting("review", "trusted_repos", (), "Repos to trust.")

    assert unlisted_repo_settings((*SETTINGS, duplicate)) == ["review.trusted_repos"]


def test_a_retired_setting_that_comes_back_is_reported() -> None:
    duplicate = Setting("work", "tracked_projects", (), "Projects with an issue.")

    assert unlisted_repo_settings((*SETTINGS, duplicate)) == ["work.tracked_projects"]


def test_no_prompt_extension_or_doc_names_a_retired_setting() -> None:
    files = [
        path
        for root in (_SRC, _DOCS)
        for path in root.rglob("*")
        if path.is_file()
        and path.suffix in {".py", ".md", ".ts", ".js", ".json", ".toml"}
        and path not in _MIGRATIONS
        and "__pycache__" not in path.parts
    ]

    named = [
        f"{path.relative_to(_SRC.parent.parent)}: {name}"
        for path in files
        for name in set(_RETIRED_NAMES.findall(path.read_text("utf-8")))
    ]

    assert named == []


def test_a_new_list_of_owners_is_reported() -> None:
    duplicate = Setting("issues", "owners", (), "Owners.")

    assert unlisted_repo_settings((*SETTINGS, duplicate)) == ["issues.owners"]
