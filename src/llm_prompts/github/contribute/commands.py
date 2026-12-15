"""Git and gh command helpers."""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from functools import cache, partial
import json
from pathlib import Path
import shutil
import subprocess
from typing import Any

from ...common.exit_reason import ExitReason
from ...git.network import run_with_retries, with_retries
from ...git.snapshot import Snapshot, read_ref_state, read_reflogs, resolve_ref
from ...git.worktrees import WorktreeEntry
from .. import api as github_api


def _git(*args: str, repo: Path) -> str:
    """Run a git command against ``repo`` and return its stripped stdout."""
    completed = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return completed.stdout.strip()


@cache
def _git_cached(repo: Path, *args: str) -> str:
    """Return ``_git``'s output, kept until ``_refs_moved``."""
    return _git(*args, repo=repo)


@cache
def _ref_state(repo: Path) -> tuple[dict[str, str], dict[str, str]]:
    """Return what ``read_ref_state`` reads, kept until ``_refs_moved``."""
    return read_ref_state(repo)


def _refs(repo: Path) -> dict[str, str]:
    """Return the sha of every ref ``read_refs`` lists, kept until ``_refs_moved``."""
    return _ref_state(repo)[0]


@cache
def _git_at_sha(repo: Path, *args: str) -> str:
    """Return ``_git``'s output for a command that names only full shas, kept for the process as a commit never changes."""
    return _git(*args, repo=repo)


@cache
def _remotes(repo: Path) -> list[str]:
    """Return the names of ``repo``'s remotes, kept until ``_track`` starts a sync or listing."""
    return _git("remote", repo=repo).splitlines()


@cache
def _snapshot(repo: Path, floor: str) -> Snapshot | None:
    """Return what the tracked branches, their earlier versions and ``refs/llm-prompts`` hold above ``floor`` when it names a ref, kept until ``_refs_moved``."""
    refs = _refs(repo)
    if resolve_ref(refs, floor) is None:
        return None
    entries = _tracked.get(repo, ())
    own = [
        ref
        for ref in ["main", *(f"refs/heads/{e.branch}" for e in entries)]
        if resolve_ref(refs, ref) is not None
    ]
    _prime_reflogs(repo, own)
    return Snapshot(
        repo,
        refs,
        floor,
        [
            *own,
            *(sha for ref in own for sha in _reflogs[repo, ref]),
            *(sha for name, sha in refs.items() if name.startswith(_LLM_PROMPTS_REFS)),
        ],
        [sha for e in entries for sha in (e.remote_head, e.copied_tip) if sha],
    )


_LLM_PROMPTS_REFS = "refs/llm-prompts/"


_tracked: dict[Path, Collection[WorktreeEntry]] = {}


_floors: dict[Path, Sequence[str]] = {}


def _track(
    repo: Path, entries: Collection[WorktreeEntry], floors: Sequence[str]
) -> None:
    """Have the snapshots of ``repo`` hold the branches and recorded heads of ``entries`` above each of ``floors``."""
    _tracked[repo] = entries
    _floors[repo] = tuple(dict.fromkeys(floors))
    _snapshot.cache_clear()
    _remotes.cache_clear()


def _ask[Answer](
    repo: Path, question: Callable[[Snapshot], Answer | None]
) -> Answer | None:
    """Return the first answer a tracked floor's snapshot gives, or None when git must be asked."""
    for floor in _floors.get(repo, ()):
        if (snapshot := _snapshot(repo, floor)) is not None and (
            answer := question(snapshot)
        ) is not None:
            return answer
    return None


_reflogs: dict[tuple[Path, str], list[str]] = {}


def _prime_reflogs(repo: Path, refs: Collection[str]) -> None:
    """Read the reflogs of the refs that are not yet known, in one pass."""
    missing = [ref for ref in dict.fromkeys(refs) if (repo, ref) not in _reflogs]
    for ref, commits in read_reflogs(repo, missing).items():
        _reflogs[repo, ref] = commits


def _reflog(repo: Path, ref: str) -> list[str]:
    """Return the commits of ``ref``'s reflog, newest first, kept until ``_refs_moved``."""
    _prime_reflogs(repo, [ref])
    return _reflogs[repo, ref]


def _refs_moved() -> None:
    """Forget the git reads that depend on where refs point. Call it after anything moves a ref."""
    _reflogs.clear()
    for cached in (_git_cached, _git_contains, _ref_state, _snapshot, _default_branch):
        cached.cache_clear()


def _heads(repo: Path) -> dict[str, str]:
    """Return the tip of each local branch."""
    return {
        name.removeprefix("refs/heads/"): sha
        for name, sha in _refs(repo).items()
        if name.startswith("refs/heads/")
    }


def _run_with_retries(argv: list[str], cwd: Path) -> str:
    """Run a network command in ``cwd`` and return its stdout, retrying transient failures with backoff."""
    return run_with_retries(
        argv, cwd=cwd, capture_output=True, text=True, check=True
    ).stdout


def _git_network(*args: str, repo: Path) -> str:
    """Run a git command that contacts a remote against ``repo`` and return its stripped stdout."""
    try:
        return _run_with_retries(["git", "-C", str(repo), *args], repo).strip()
    finally:
        _refs_moved()


def _gh_json(*args: str, repo: Path) -> Any:
    """Run a ``gh`` command against ``repo`` and parse its stdout as JSON, if any."""
    stdout = _run_with_retries(["gh", *args], repo)
    return json.loads(stdout) if stdout.strip() else None


def _gh_installed() -> bool:
    """Return whether the gh CLI is on PATH."""
    return shutil.which("gh") is not None


@cache
def _gh_repo_name(repo: Path) -> str:
    """Return the current ``owner/name`` of ``repo``'s base repository through gh.

    ``gh pr list --author`` searches by repository name, and search does not follow a moved repository.
    """
    return str(
        _gh_json("repo", "view", "--json", "nameWithOwner", repo=repo)["nameWithOwner"]
    )


_API_PR_QUALIFIERS = {"all": "", "open": "is:open", "merged": "is:merged"}


def _pr_list(repo: Path, state: str, fields: str) -> list[Any]:
    """List the current user's PRs in ``state`` with ``fields``, through gh or the GitHub API."""
    if _gh_installed():
        author_state = (
            ["--author", "@me", "--state", state]
            if state == "all"
            else ["--state", state, "--author", "@me"]
        )
        try:
            return list(
                _gh_json(
                    "pr",
                    "list",
                    *author_state,
                    "--json",
                    fields,
                    "--limit",
                    "1000",
                    "--repo",
                    _gh_repo_name(repo),
                    repo=repo,
                )
            )
        except subprocess.CalledProcessError as error:
            raise ExitReason(
                "pr_list_failed", f"gh pr list failed: {first_stderr_line(error)}"
            ) from error
    return with_retries(
        partial(github_api.pr_list, repo, _API_PR_QUALIFIERS[state], fields.split(","))
    )


def _pr_view(repo: Path, number: int, fields: str) -> Any:
    """Fetch ``fields`` of PR ``number``, through gh or the GitHub API. ``isDraft`` alone uses REST, which has its own rate limit."""
    if _gh_installed():
        if fields == "isDraft":
            pull = _gh_json(
                "api", f"repos/{_gh_repo_name(repo)}/pulls/{number}", repo=repo
            )
            return {"isDraft": pull["draft"]}
        return _gh_json("pr", "view", str(number), "--json", fields, repo=repo)
    return with_retries(partial(github_api.pr_view, repo, number, fields.split(",")))


@cache
def _default_branch(repo: Path, remote: str) -> str:
    """Return the branch ``remote`` points its HEAD at, else the checked-out branch's same-named upstream there, else ``main``."""
    prefix = f"refs/remotes/{remote}/"
    head = _ref_state(repo)[1].get(f"{prefix}HEAD", "")
    if head.startswith(prefix):
        return head.removeprefix(prefix)
    try:
        tracked = _git("rev-parse", "--abbrev-ref", "@{u}", repo=repo)
        if tracked == f"{remote}/{_git('branch', '--show-current', repo=repo)}":
            return tracked.removeprefix(f"{remote}/")
    except subprocess.CalledProcessError:
        pass
    return "main"


def _contains(repo: Path, ancestor: str, sha: str) -> bool:
    """Return whether ``sha`` has ``ancestor`` in its history."""
    known = _ask(repo, lambda snapshot: snapshot.is_ancestor(ancestor, sha))
    return _git_contains(repo, ancestor, sha) if known is None else known


@cache
def _git_contains(repo: Path, ancestor: str, sha: str) -> bool:
    try:
        _git("merge-base", "--is-ancestor", ancestor, sha, repo=repo)
    except subprocess.CalledProcessError as error:
        if error.returncode == 1:
            return False
        raise
    return True


def first_stderr_line(error: subprocess.CalledProcessError) -> str:
    """Return the first line of a failed command's stderr."""
    stderr = error.stderr or ""
    if isinstance(stderr, bytes):
        stderr = stderr.decode(errors="replace")
    return stderr.strip().split("\n")[0]


_ELLIPSIS = "\u2026"


def _rejoin_headline(headline: str, body: str) -> str:
    """Reassemble a GitHub-truncated headline using its commit body's first line.

    GitHub truncates a long ``messageHeadline`` with a trailing ellipsis, moving
    the rest of the subject to ``messageBody``'s first line, prefixed with the
    same ellipsis character.
    """
    body_first_line = body.splitlines()[0] if body else ""
    if headline.endswith(_ELLIPSIS) and body_first_line.startswith(_ELLIPSIS):
        return headline[:-1] + body_first_line[1:]
    return headline


def _branch_exists(repo: Path, branch: str) -> bool:
    return branch in _heads(repo)


def _commit_shas(repo: Path, floor: str, ref: str) -> list[str]:
    """Return the commits ``ref`` has on ``floor``, oldest first."""
    snapshot = _snapshot(repo, floor)
    if snapshot and (known := snapshot.shas(floor, ref)) is not None:
        return known
    return _git_cached(repo, "rev-list", "--reverse", f"{floor}..{ref}").splitlines()


def _commit_identity(repo: Path, sha: str) -> str:
    known = _ask(repo, lambda snapshot: snapshot.identity(sha))
    return _logged_identity(repo, sha) if known is None else known


@cache
def _logged_identity(repo: Path, sha: str) -> str:
    """Return the author time and subject of ``sha``, which never change."""
    return _git(
        "log", "--no-show-signature", "-1", "--format=%at%x09%s", sha, repo=repo
    )
