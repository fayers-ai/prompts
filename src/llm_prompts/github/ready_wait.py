"""The checks of `contribute ready`: its local-review status and its CI wait."""

from __future__ import annotations

from functools import partial
from pathlib import Path
import shutil
import subprocess
import sys

from llm_prompts.common.exit_reason import ExitReason
from llm_prompts.config.settings import configured
from llm_prompts.git.network import stderr_text, with_retries
from llm_prompts.guards.gate import guards_active
from llm_prompts.guards.push.review_block import review_block
from llm_prompts.guards.receipts import gate_label, review_by, reviewed, shell_session
from llm_prompts.watch.core.source import WatchError
from llm_prompts.watch.sources.pr.reviews import unresolved_threads

from . import api as github_api


def _git() -> str:
    """Return the git on the current PATH, read per call."""
    return shutil.which("git") or "git"


def _gh() -> str:
    """Return the gh on the current PATH, read per call."""
    return shutil.which("gh") or "gh"


LOCAL_REVIEW = {
    "state": "success",
    "context": "local-review",
    "description": "A clean pr-review covers this head's diff",
}
REVIEW_TIER_CONTEXT = "review-tier"


def _local_review(by: dict[str, str]) -> dict[str, str]:
    """Return the ``local-review`` status, naming the reviewer in ``by``."""
    session = by.get("session")
    reviewer = by.get("reviewer") or (f"session {session}" if session else "")
    if not reviewer:
        return LOCAL_REVIEW
    description = f"A clean pr-review by {reviewer} covers {by['sha'][:12]}"
    return {**LOCAL_REVIEW, "description": description[:140]}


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


def _is_checkout_of(repo: Path, owner: str, name: str) -> bool:
    """Whether ``repo`` is a checkout of ``owner/name``.

    Returns:
        True if its base repo is ``owner/name``.
    """
    try:
        return github_api.base_repo(repo) == (owner, name)
    except ExitReason:
        return False


def _known_checkout(owner: str, name: str) -> Path | None:
    """Return a recorded primary checkout of ``owner/name`` that exists on disk.

    Returns:
        Its path, or None where none is recorded or the record is unreadable.
    """
    from llm_prompts.git.worktrees import CorruptRecord, load_entries, record_path

    try:
        entries = load_entries(record_path())
    except CorruptRecord:
        return None
    for entry in entries:
        path = Path(entry.repo)
        if path.is_dir() and _is_checkout_of(path, owner, name):
            return path
    return None


def post_local_review(
    repo: Path, owner: str, name: str, number: int, head: str = ""
) -> list[str]:
    """Post ``local-review`` on PR ``number``'s head if a clean review covers it.

    Returns:
        Why a pi session may not ready the PR, if it may not.
    """
    strict = bool(guards_active() and configured("reviews.require_local_review"))
    if strict and not _is_checkout_of(repo, owner, name):
        if (known := _known_checkout(owner, name)) is None:
            return [
                (
                    f"#{number}: run contribute ready from a checkout of"
                    f" {owner}/{name}, so its receipts can match."
                    " None is recorded here. Run"
                    f" `fai-prompts contribute ready --repo {owner}/{name}"
                    f" --tier <tier> {number}` after `cd`ing into one"
                )
            ]
        repo = known
    return _review_head(repo, owner, name, number, head)


def _uncovered(
    repo: Path, number: int, sha: str, by: dict[str, str], *, strict: bool
) -> list[str] | None:
    """Return why no ``local-review`` status goes on head ``sha``.

    Outside ``strict`` mode the reason is printed as a warning, and the list is empty.

    Returns:
        The reasons, or None where the clean review ``by`` covers ``sha``.
    """
    session = shell_session()
    if not reviewed(repo, sha or "refs/pull/unfetched", session):
        if strict and not sha:
            return [
                (
                    f"#{number}: fetching its head failed, so no receipt can match it."
                    " Retry the fetch first, then run the review."
                )
            ]
        if strict:
            return [
                review_block("readying the PR", gate_label(repo), repo, sha, session)
            ]
        print(
            f"#{number}: no clean pr-review covers head {sha[:7] or 'unfetched'},"
            " so a review:agent PR needs a human",
            file=sys.stderr,
        )
        return []
    if not sha:
        return ["its head could not be fetched, so no local-review status"] * strict
    if by.get("sha", sha) == sha:
        return None
    stale = (
        f"#{number}: the clean pr-review covers {by['sha'][:12]}, not head {sha[:12]}."
    )
    if not strict:
        print(f"{stale} A review:agent PR then needs a human.", file=sys.stderr)
    return [f"{stale} Re-run the independent review on the new head."] * strict


def _review_head(
    repo: Path, owner: str, name: str, number: int, head: str = ""
) -> list[str]:
    """Post ``local-review`` on PR ``number``'s head if a clean review covers it.

    ``head`` is the head sha the PR API gives, fetched while GitHub has no pull ref yet.

    Returns:
        Why a pi session may not ready the PR, if it may not.

    Raises:
        CalledProcessError: The status post failed other than with HTTP 403.
    """
    strict = bool(guards_active() and configured("reviews.require_local_review"))
    sha = _fetch_head(repo, owner, name, number, head)
    by = review_by(repo, sha) if sha else {}
    if (blocks := _uncovered(repo, number, sha, by, strict=strict)) is not None:
        return blocks
    try:
        with_retries(
            partial(
                github_api.request,
                "POST",
                f"/repos/{owner}/{name}/statuses/{sha}",
                _local_review(by),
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
        return [f"the local-review status post failed ({stderr_text(error)})"] * strict
    _rerun_pr_event(owner, name, number, sha)
    return []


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
