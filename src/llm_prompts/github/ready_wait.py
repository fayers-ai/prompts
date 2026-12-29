"""The checks of `contribute ready`: its review-tier status and its CI wait."""

from __future__ import annotations

from functools import partial
import shutil
import subprocess
import sys
from typing import TYPE_CHECKING

from llm_prompts.common.exit_reason import ExitReason
from llm_prompts.git.network import stderr_text, with_retries
from llm_prompts.watch.core.source import WatchError
from llm_prompts.watch.sources.pr.reviews import unresolved_threads

from . import api as github_api

if TYPE_CHECKING:
    from pathlib import Path


def _git() -> str:
    """Return the git on the current PATH, read per call."""
    return shutil.which("git") or "git"


def _gh() -> str:
    """Return the gh on the current PATH, read per call."""
    return shutil.which("gh") or "gh"


REVIEW_TIER_CONTEXT = "review-tier"


def _fetch(repo: Path, url: str, ref: str) -> str:
    try:
        for args in (["fetch", "-q", url, ref], ["rev-parse", "FETCH_HEAD"]):
            sha = subprocess.run(
                [_git(), "-C", str(repo), *args],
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


def post_review_tier(owner: str, name: str, number: int, sha: str, tier: str) -> None:
    """Post ``review-tier``, described as ``tier``, on PR ``number``'s head ``sha``.

    Raises:
        CalledProcessError: The status post failed, so the PR must not be readied.
    """
    with_retries(
        partial(
            github_api.request,
            "POST",
            f"/repos/{owner}/{name}/statuses/{sha}",
            {
                "state": "success",
                "context": REVIEW_TIER_CONTEXT,
                "description": tier,
            },
        )
    )
    _rerun_pr_event(owner, name, number, sha)


def _rerun_pr_event(owner: str, name: str, number: int, sha: str) -> None:
    """Rerun PR ``number``'s latest ``PR event`` run.

    Project automation then reads its new ``review-tier`` status.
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
    except (subprocess.CalledProcessError, ExitReason) as error:
        reason = (
            stderr_text(error)
            if isinstance(error, subprocess.CalledProcessError)
            else str(error)
        )
        print(
            f"#{number}: could not rerun its PR event run ({reason})."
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
    if not threads:
        _request_threads_recheck(slug)
    return [f"unresolved review threads: {', '.join(threads)}"] * bool(threads)


def _request_threads_recheck(slug: str) -> None:
    """Ask the CI automation to repair ``slug``'s ``blocked:threads`` labels.

    GitHub runs no workflow when a thread is resolved.

    Best effort: a failure only prints a note.
    """
    try:
        subprocess.run(
            [
                _gh(),
                "api",
                f"repos/{slug}/dispatches",
                "-f",
                "event_type=threads-recheck",
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as error:
        print(f"threads-recheck dispatch for {slug} failed ({error})", file=sys.stderr)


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
            f"Wait with: fai-prompts watch gh-pr --repo {slug} {number} --until ci.",
            file=sys.stderr,
        )
