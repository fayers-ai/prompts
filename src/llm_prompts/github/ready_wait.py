"""The checks of `contribute ready`: its local-review status and its CI wait."""

from __future__ import annotations

from functools import partial
import json
import shutil
import subprocess
import sys
from typing import TYPE_CHECKING

from llm_prompts.config.settings import configured
from llm_prompts.git.network import stderr_text, with_retries
from llm_prompts.guards.gate import guards_active
from llm_prompts.guards.receipts import gate_label, review_block, reviewed
from llm_prompts.watch.core.source import WatchError
from llm_prompts.watch.sources.pr.reviews import unresolved_threads

from . import api as github_api

if TYPE_CHECKING:
    from pathlib import Path

GIT = shutil.which("git") or "git"
LOCAL_REVIEW = {
    "state": "success",
    "context": "local-review",
    "description": "A clean pr-review covers this head's diff",
}


def _fetch(repo: Path, url: str, ref: str) -> str:
    try:
        for args in (["fetch", "-q", url, ref], ["rev-parse", "FETCH_HEAD"]):
            sha = subprocess.run(
                [GIT, "-C", str(repo), *args],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
    except subprocess.CalledProcessError:
        return ""
    return sha


def _fetch_head(repo: Path, owner: str, name: str, number: int, head: str) -> str:
    """Fetch PR ``number``'s head, by ``head`` while GitHub lacks its pull ref.

    Returns:
        The head sha, or "" if neither fetch works.
    """
    url = f"https://github.com/{owner}/{name}.git"
    return _fetch(repo, url, f"refs/pull/{number}/head") or (
        head and _fetch(repo, url, head)
    )


def post_local_review(
    repo: Path, owner: str, name: str, number: int, head: str = ""
) -> list[str]:
    """Post ``local-review`` on PR ``number``'s head if a clean review covers it.

    ``head`` is the head sha the PR API gives, fetched while GitHub has no pull ref yet.

    Returns:
        Why a pi session may not ready the PR, if it may not.

    Raises:
        CalledProcessError: The status post failed other than with HTTP 403.
    """
    sha = _fetch_head(repo, owner, name, number, head)
    if not reviewed(repo, sha or "refs/pull/unfetched"):
        if guards_active() and configured("reviews.require_local_review"):
            return [review_block("readying the PR", gate_label(repo))]
        print(
            f"#{number}: no clean pr-review covers head {sha[:7] or 'unfetched'},"
            " so a review:agent PR needs a human",
            file=sys.stderr,
        )
        return []
    if not sha:
        return []
    try:
        with_retries(
            partial(
                github_api.request,
                "POST",
                f"/repos/{owner}/{name}/statuses/{sha}",
                LOCAL_REVIEW,
            )
        )
    except subprocess.CalledProcessError as error:
        if not stderr_text(error).startswith("HTTP 403"):
            raise
        print(
            f"#{number}: skipped the local-review status ({stderr_text(error)})."
            " A review:agent PR then needs a human.",
            file=sys.stderr,
        )
        return []
    _rerun_pr_event(owner, name, number, sha)
    return []


def _rerun_pr_event(owner: str, name: str, number: int, sha: str) -> None:
    """Rerun PR ``number``'s latest ``PR event`` run.

    Project automation then reads its new ``local-review`` status.
    """
    runs = f"/repos/{owner}/{name}/actions/runs"
    try:
        run = next(
            run
            for run in github_api.request(
                "GET", f"{runs}?head_sha={sha}&event=pull_request"
            )["workflow_runs"]
            if run["name"] == "PR event" and run["display_title"] == str(number)
        )
        github_api.request("POST", f"{runs}/{run['id']}/rerun")
    except StopIteration:
        pass
    except subprocess.CalledProcessError as error:
        print(
            f"#{number}: could not rerun its PR event run ({stderr_text(error)})."
            " Its codeowner-review may wait for the next PR event.",
            file=sys.stderr,
        )


def thread_blockers(slug: str, number: int) -> list[str]:
    """Read why PR ``number`` of ``slug`` waits on its review threads.

    Returns:
        Its unresolved review threads that the base branch rules require
        resolved, or why they could not be read, as one reason, else none.
    """
    try:
        threads = unresolved_threads(slug, number)
    except WatchError as error:
        return [f"unreadable review threads ({error})"]
    return [f"unresolved review threads: {', '.join(threads)}"] * bool(threads)


def not_ready(number: int, blocked: list[str], ci: str, failing: str = "") -> str:
    """Say why PR ``number`` is not marked ready.

    Returns:
        Its ``blocked`` reasons, else its ``ci`` state, as one message,
        naming the ``failing`` checks (comma separated) where there are any.
    """
    why = f"blocked by {', '.join(blocked)}" if blocked else f"CI is {ci}"
    why += f". Failing: {failing.replace(',', ', ')}" * bool(failing)
    hint = (
        "\nGitHub runs no CI or PR events (body edits, reruns) while the PR"
        " conflicts. Rebase it on main first."
    ) * ("a merge conflict" in blocked)
    return f"#{number}: not marked ready ({why}){hint}"


def note_pending(ci: str, slug: str, number: int) -> None:
    """Print to stderr the command that waits for a pending CI."""
    if ci == "pending":
        print(
            f"Wait with: llm-prompts watch gh-pr --repo {slug} {number} --until ci.",
            file=sys.stderr,
        )


def yappy_labels(slug: str) -> list[str]:
    """Read the yappy tier labels from the PR body limits of ``slug``.

    Returns:
        The labels, none where ``slug`` has no limits file.

    Raises:
        CalledProcessError: When GitHub fails other than with a missing file.
    """
    try:
        text = subprocess.run(
            [
                *("gh", "api", f"repos/{slug}/contents/.github/pr-body.json"),
                *("-H", "Accept: application/vnd.github.raw+json"),
            ],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    except subprocess.CalledProcessError as error:
        if "404" in (error.stderr or ""):
            return []
        raise
    return [tier["label"] for tier in json.loads(text).get("yappyTiers", [])]


def yappy_blockers(slug: str, labels: list[str]) -> list[str]:
    """List the yappy tier labels among ``labels`` of a PR of ``slug``.

    Returns:
        The labels that block marking the PR ready.
    """
    try:
        tiers = yappy_labels(slug)
    except subprocess.CalledProcessError as error:
        return [f"unreadable PR body limits ({stderr_text(error)})"]
    return [label for label in labels if label in tiers]
