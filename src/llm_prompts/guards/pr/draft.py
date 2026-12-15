"""Whether `gh pr create` opens a PR ready in a repo the contribute flow manages."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from llm_prompts.guards.receipts import _git
from llm_prompts.tools.repos import TOOLS, ci_url, repo_url

if TYPE_CHECKING:
    from pathlib import Path

_DRAFT = {"--draft", "-d", "--draft=true"}
_REPO_FLAGS = {"--repo", "-R"}
_MANAGED = {
    url.removeprefix("https://github.com/").split("/", 1)[1]
    for url in (*map(repo_url, TOOLS), ci_url())
}
_BLOCK = (
    "MUST open the PR as a draft: rerun it as `gh pr create --draft ...`, then mark"
    " it ready with `fai-prompts contribute ready --tier <tier> --repo <owner>/<repo>"
    " <n>`. CI asks Copilot to review a PR opened ready without the review:agent"
    " label, and `contribute ready` adds that label before it marks the PR ready."
)


def _names(words: list[str], checkout: Path | None) -> set[str]:
    """Return the PR's possible repo names: the --repo value's, else every remote's.

    Names, not `owner/name`s, so a fork clone whose only remote is the fork matches.
    """
    for index, word in enumerate(words):
        if word in _REPO_FLAGS and index + 1 < len(words):
            return {words[index + 1].rsplit("/", 1)[-1]}
        if word.startswith("--repo="):
            return {word.rsplit("/", 1)[-1]}
    if checkout is None:
        return set()
    remotes = _git(checkout, "remote", "-v") or ""
    return set(re.findall(r"github\.com[:/][^/\s]+/([^/\s]+?)(?:\.git)?\s", remotes))


def in_managed_repo(words: list[str], checkout: Path | None) -> bool:
    """Return whether the --repo value, else a remote, names a managed repo."""
    return bool(_names(words, checkout) & _MANAGED)


def ready_block(words: list[str], checkout: Path | None) -> str | None:
    """Return the block for `gh pr create` words opening a managed PR ready."""
    draft = False
    for word in words:
        if word in _DRAFT:
            draft = True
        elif word == "--draft=false":
            draft = False
    return None if draft or not in_managed_repo(words, checkout) else _BLOCK
