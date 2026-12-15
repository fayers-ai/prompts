"""Label a PR with its review tier and mark it ready."""

from __future__ import annotations

from functools import partial
import json
from pathlib import Path
import sys

from ....git.network import with_retries
from ... import api as github_api
from ...ready_wait import _fetch_head, post_local_review, post_review_tier
from ..commands import _gh_installed, _run_with_retries
from ..update import REVIEW_LABEL_PREFIX


def mark_ready_labelled(repo: Path, number: int, tier: str, is_draft: bool) -> bool:
    """Post PR ``number``'s ``local-review`` status and add its ``review-tier`` status and ``review:<tier>`` label, then mark it ready if it is a draft, so both are on it when it becomes ready.

    Returns:
        False, after printing why, if the status is blocked, leaving the PR unlabelled and as it was.
    """
    owner, name = github_api.base_repo(repo)
    if blocked := post_local_review(repo, owner, name, number):
        print(
            f"#{number}: not marked ready, left as it was ({'; '.join(blocked)})",
            file=sys.stderr,
        )
        return False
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
    return True


def pr_review_tier(repo: Path, number: int) -> str | None:
    """Return the tier in PR ``number``'s ``review:<tier>`` label, or None where it has none."""
    if _gh_installed():
        names = json.loads(
            _run_with_retries(
                ["gh", "pr", "view", str(number), "--json", "labels"], repo
            )
        )["labels"]
        labels = [label["name"] for label in names]
    else:
        view = with_retries(
            partial(
                github_api.pr_view,
                repo,
                number,
                ["labels(first: 50) { nodes { name } }"],
            )
        )
        labels = [label["name"] for label in view["labels"]["nodes"]]
    tiers = [
        label.removeprefix(REVIEW_LABEL_PREFIX)
        for label in labels
        if label.startswith(REVIEW_LABEL_PREFIX)
    ]
    return tiers[0] if tiers else None
