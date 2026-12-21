"""Review receipts of single commits, keyed by the patch-id of each commit's diff."""

from __future__ import annotations

from functools import partial
import json
from typing import TYPE_CHECKING

from llm_prompts.guards.receipts import (
    FINDINGS_REFUSED,
    REVIEW_DECLINED,
    REVIEW_FINDINGS,
    REVIEW_SCOPED,
    REVIEWED,
    ReceiptStore,
    _git,
    _patch_id,
    _review_base,
    review_store,
    shell_session,
)

if TYPE_CHECKING:
    from pathlib import Path

REVIEWED_COMMITS = "\0reviewed commits"
_COMMIT_REVIEWS_KEPT = 1024
_COMMIT_CHANGES: dict[str, dict[str, bool]] = {
    REVIEW_SCOPED: {"scoped": True},
    REVIEW_FINDINGS: {"findings": True, "clean": False},
    REVIEW_DECLINED: {"findings": False, "clean": True},
    REVIEWED: {"clean": True},
}


def commit_key(toplevel: Path, rev: str) -> str:
    """Return the stable patch-id of one commit's diff.

    The key is "" for an empty diff, or a random value where git fails. The diff has
    no context lines, so a rebase that edits nearby lines keeps the key.
    """
    return _patch_id(toplevel, "-U0", f"{rev}^", rev)


def _commit_reviews(toplevel: Path) -> dict[str, dict[str, str | bool]]:
    """Return the stored review of each commit, by the key of its diff."""
    stored = ReceiptStore().stored(review_store(toplevel), REVIEWED_COMMITS)
    reviews: dict[str, dict[str, str | bool]] = json.loads(stored or "{}")
    return reviews


def _set_commit_review(key: str, change: dict[str, str | bool], old: str | None) -> str:
    """Return the commit reviews with ``change`` merged into ``key``'s, moved last."""
    reviews = json.loads(old or "{}")
    merged = {**reviews.pop(key, {}), **change}
    return json.dumps(dict([*reviews.items(), (key, merged)][-_COMMIT_REVIEWS_KEPT:]))


def record_commit_review(top: Path, command: str, commit: str) -> int:
    """Store the review of one commit under the command.

    Returns:
        The exit code, 1 where the commit is unknown.
    """
    sha = _git(top, "rev-parse", "--verify", "-q", f"{commit}^{{commit}}")
    if not sha:
        return 1
    sha = sha.strip()
    key = commit_key(top, sha)
    if command == REVIEWED and _commit_reviews(top).get(key, {}).get("findings"):
        return FINDINGS_REFUSED
    by = {"session": shell_session(), "sha": sha}
    change: dict[str, str | bool] = {
        **_COMMIT_CHANGES[command],
        **(by if command in {REVIEWED, REVIEW_DECLINED} else {}),
    }
    ReceiptStore().update(
        review_store(top), REVIEWED_COMMITS, partial(_set_commit_review, key, change)
    )
    return 0


def uncovered_commits(
    toplevel: Path, rev: str = "HEAD", session: str = ""
) -> list[str]:
    """Return the commits of the revision past the base branch without a clean review.

    A merge is covered where it has no changes of its own. A review the session
    ``session`` wrote does not count.
    """
    base = _git(toplevel, "merge-base", _review_base(toplevel), rev)
    listed = base and _git(toplevel, "rev-list", "--parents", f"{base.strip()}..{rev}")
    if listed is None or base is None:
        return [rev]
    reviews = _commit_reviews(toplevel)
    uncovered = []
    for line in listed.splitlines():
        sha, *parents = line.split()
        if len(parents) > 1:
            remerged = _git(toplevel, "show", "--remerge-diff", "--format=", sha)
            covered = remerged is not None and not remerged.strip()
        else:
            key = commit_key(toplevel, sha)
            review = reviews.get(key, {})
            covered = not key or bool(
                review.get("scoped")
                and review.get("clean")
                and not review.get("findings")
                and not (session and review.get("session") == session)
            )
        if not covered:
            uncovered.append(sha)
    return uncovered
