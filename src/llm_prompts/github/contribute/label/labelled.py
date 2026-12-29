"""Label a PR with its review tier and mark it ready."""

from __future__ import annotations

from functools import partial
from pathlib import Path

from ....git.network import with_retries
from ... import api as github_api
from ...ready_wait import _fetch_head, post_review_tier
from ..commands import _gh_installed, _run_with_retries
from ..update import REVIEW_LABEL_PREFIX


def mark_ready_labelled(repo: Path, number: int, tier: str, is_draft: bool) -> None:
    """Post PR ``number``'s ``review-tier`` status and ``review:<tier>`` label, then mark it ready if it is a draft, so both are on it when it becomes ready."""
    owner, name = github_api.base_repo(repo)
    post_review_tier(
        owner, name, number, _fetch_head(repo, owner, name, number, ""), tier
    )
    label = f"{REVIEW_LABEL_PREFIX}{tier}"
    if _gh_installed():
        _run_with_retries(["gh", "pr", "edit", str(number), "--add-label", label], repo)
        if is_draft:
            _run_with_retries(["gh", "pr", "ready", str(number)], repo)
    else:
        with_retries(partial(github_api.add_label, repo, number, label))
        if is_draft:
            with_retries(partial(github_api.mark_ready, repo, number))
