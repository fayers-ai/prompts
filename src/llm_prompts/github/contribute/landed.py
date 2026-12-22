"""Landed-branch detection and base refs."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
import contextlib
from functools import partial
import json
from pathlib import Path
import subprocess
import time

from ... import home
from ...common.jsonfile import write_json_atomic
from ...git import main_sync
from ...git.squash_subject import SQUASH_SUFFIX
from ...git.worktrees import WorktreeEntry
from .. import api as github_api
from ..state.unrecorded import without_open_prs
from .commands import (
    _default_branch,
    _gh_installed,
    _gh_repo_name,
    _git,
    _git_cached,
    _git_network,
    _pr_list,
    _pr_view,
    _rejoin_headline,
    _remotes,
)
from .models import (
    HELD_COMMITS,
    LANDED_RULES,
    UNRECORDED_DAYS,
    UNRECORDED_NAMES,
    Commit,
    OpenPr,
    Pr,
)
from .record import _repo_key, checkouts
from .tips import _diff_of, _patch_id, _prime_diffs


def fetch_base(repo: Path, remote: str) -> None:
    """Fetch the default branch from ``remote`` so the base ref is up to date."""
    _git_network("fetch", "--quiet", remote, _default_branch(repo, remote), repo=repo)


def base_ref(repo: Path) -> str:
    """Return the base ref to diff against: the default branch of ``upstream`` post-fork, else of ``origin``."""
    remote = "upstream" if "upstream" in _remotes(repo) else "origin"
    return f"{remote}/{_default_branch(repo, remote)}"


def stale_main_warning(repo: Path, base: str) -> str | None:
    """Warn if a commit on ``main`` is already reachable from ``base`` (e.g. squash-merged upstream)."""
    output = _git_cached(repo, "cherry", base, "main")
    if not any(line.startswith("-") for line in output.splitlines()):
        return None
    return (
        "warning: local main has commits already merged upstream that are not "
        f"ancestors of {base} - fix with: fai-prompts update"
    )


def _landed(
    repo: Path,
    base: str,
    squashes: Mapping[str, Sequence[tuple[str, int]]],
    branch: str,
) -> bool:
    """Return whether ``base`` holds ``branch``'s content.

    It does when ``base`` has every patch, a squash with the branch's first or last subject and the same diff, a squash made at or after each own commit with its subject and every file that commit changes, every file the branch changes as the branch has it, or a commit that once held the branch's content.
    """
    rows = [
        row.split("\t", 3)
        for row in _git(
            "log",
            "--right-only",
            "--cherry-mark",
            "--no-merges",
            "--format=%m%x09%H%x09%ct%x09%s",
            f"{base}...{branch}",
            repo=repo,
        ).splitlines()
    ]
    if all(mark == "=" for mark, *_ in rows):
        return True
    floor = _git("merge-base", base, branch, repo=repo)
    tip = _git("rev-parse", branch, repo=repo)
    edited = {
        commit: (int(made), squashes.get(SQUASH_SUFFIX.sub("", subject), ()))
        for mark, commit, made, subject in rows
        if mark != "="
    }
    _prime_diffs(
        repo,
        [
            (floor, tip),
            *(("", commit) for commit in edited),
            *(
                ("", sha)
                for *_, subject in rows
                for sha, _ in squashes.get(SQUASH_SUFFIX.sub("", subject), ())
            ),
        ],
    )
    changed = sorted(_diff_of(repo, tip, floor).paths)
    return (
        _diff_of(repo, tip, floor).patch_id
        in {
            _patch_id(repo, sha)
            for subject in {rows[0][3], rows[-1][3]}
            for sha, _ in squashes.get(subject, ())
        }
        or not changed
        or all(
            any(
                at >= made and _diff_of(repo, commit).paths <= _diff_of(repo, sha).paths
                for sha, at in found
            )
            for commit, (made, found) in edited.items()
        )
        or main_sync.run_git(
            repo, "diff", "--quiet", base, tip, "--", *changed
        ).returncode
        == 0
        or _held_once(repo, base, floor, tip, changed)
    )


def _held_once(
    repo: Path, base: str, floor: str, tip: str, changed: Sequence[str]
) -> bool:
    """Return whether one of the first ``HELD_COMMITS`` commits after ``floor`` on ``base`` that change ``changed`` already held ``tip``: merging ``tip`` into it changes nothing."""
    rows = _git(
        "log",
        "--reverse",
        "--format=%H %T",
        f"{floor}..{base}",
        "--",
        *changed,
        repo=repo,
    ).splitlines()
    for sha, tree in (row.split() for row in rows[:HELD_COMMITS]):
        merged = main_sync.run_git(repo, "merge-tree", "--write-tree", sha, tip)
        if merged.returncode == 0 and merged.stdout.strip() == tree:
            return True
    return False


def _landed_tips_path() -> Path:
    return home.state_dir("landed-tips.json")


def _known_landed_tips(repo: Path, base_sha: str) -> tuple[set[str], set[str]]:
    """Return the branch tips found landed on an earlier base that ``base_sha`` contains, and those found not landed on ``base_sha`` itself."""
    try:
        stored = json.loads(_landed_tips_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set(), set()
    entry = stored.get(_repo_key(repo), {})
    old = entry.get("base")
    if (
        not old
        or main_sync.run_git(
            repo, "merge-base", "--is-ancestor", old, base_sha
        ).returncode
    ):
        return set(), set()
    same = old == base_sha and entry.get("rules") == LANDED_RULES
    missing = set(entry.get("not_landed", ())) if same else set()
    return set(entry.get("tips", ())), missing


def _save_landed_tips(
    repo: Path, base_sha: str, tips: Collection[str], not_landed: Collection[str]
) -> None:
    path = _landed_tips_path()
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        stored = {}
    stored[_repo_key(repo)] = {
        "base": base_sha,
        "tips": sorted(tips),
        "not_landed": sorted(not_landed),
        "rules": LANDED_RULES,
    }
    with contextlib.suppress(OSError):
        write_json_atomic(path, stored)


def _squashes(repo: Path, base: str) -> dict[str, list[tuple[str, int]]]:
    """Map each squash-merge subject on ``base``, without its PR suffix, to its commits and their commit times."""
    squashes: dict[str, list[tuple[str, int]]] = {}
    for row in _git("log", "--format=%H%x09%ct%x09%s", base, repo=repo).splitlines():
        sha, at, subject = row.split("\t", 2)
        if SQUASH_SUFFIX.search(subject):
            squashes.setdefault(SQUASH_SUFFIX.sub("", subject), []).append(
                (sha, int(at))
            )
    return squashes


def unrecorded_warning(
    repo: Path, entries: Sequence[WorktreeEntry], tool: str
) -> str | None:
    """Warn about the unrecorded local branches of ``tool``'s checkout whose content has not landed on the base, newest first.

    Only a branch checked out in a worktree or with a commit in the last ``UNRECORDED_DAYS`` days counts, and ``backup/`` branches and branches with an open PR never do.
    A repo with no remote has no base, so it never warns.
    """
    base = base_ref(repo)
    rows = (
        _git(
            "for-each-ref",
            f"--no-merged={base}",
            "--sort=-committerdate",
            "--format=%(committerdate:unix)%09%(objectname)%09%(refname:short)",
            "refs/heads",
            repo=repo,
        ).splitlines()
        if _remotes(repo)
        else []
    )
    if not rows:
        return None
    key = _repo_key(repo)
    skipped = {e.branch for e in entries if e.repo == key} | {base.split("/", 1)[1]}
    checked_out = {c.branch for c in checkouts(repo)}
    since = time.time() - UNRECORDED_DAYS * 86400
    squashes = _squashes(repo, base)
    candidates = [
        (tip, branch)
        for at, tip, branch in (row.split("\t", 2) for row in rows)
        if branch not in skipped
        and not branch.startswith("backup/")
        and (branch in checked_out or int(at) >= since)
    ]
    base_sha = _git("rev-parse", base, repo=repo)
    known, missing = _known_landed_tips(repo, base_sha)
    unknown = [
        (tip, branch) for tip, branch in candidates if tip not in known | missing
    ]
    landed = partial(_landed, repo, base, squashes)
    hits: dict[tuple[str, str], bool] = {}
    if unknown:
        with ThreadPoolExecutor(max_workers=min(8, len(unknown))) as pool:
            hits = dict(zip(unknown, pool.map(landed, [b for _, b in unknown])))
    found = {tip for (tip, _), hit in hits.items() if hit}
    missing |= {tip for (tip, _), hit in hits.items() if not hit}
    _save_landed_tips(
        repo,
        base_sha,
        {tip for tip, _ in candidates if tip in known} | found,
        missing,
    )
    branches = without_open_prs(
        [branch for tip, branch in candidates if tip in missing],
        partial(_pr_list, repo, "open", "headRefName"),
    )
    if not branches:
        return None
    names = ", ".join(branches[:UNRECORDED_NAMES])
    more = ", ..." if len(branches) > UNRECORDED_NAMES else ""
    return (
        f"warning: {len(branches)} local branch(es) with commits not on {base}"
        f" are not recorded: {names}{more}."
        " To copy a checked-out one into main, record it with"
        f" `fai-prompts contribute sync --tool {tool} --branch BRANCH`."
        " To delete one that no worktree has checked out, discarding its unlanded commits, run"
        f" `fai-prompts contribute prune-unrecorded --tool {tool} --drop BRANCH`."
    )


def _pr_commits_or_none(repo: Path, number: int) -> tuple[Commit, ...] | None:
    """Fetch a PR's commits, or ``None`` when the fetch fails."""
    try:
        return _pr_commits(repo, number)
    except (subprocess.CalledProcessError, json.JSONDecodeError):
        return None


def _pr_commits(repo: Path, number: int) -> tuple[Commit, ...]:
    """Fetch a PR's own commits via ``gh pr view``."""
    view = _pr_view(repo, number, "commits")
    return tuple(
        Commit(
            sha=commit["oid"],
            subject=_rejoin_headline(commit["messageHeadline"], commit["messageBody"]),
            paths=(),
            authored_date=commit["authoredDate"],
        )
        for commit in view["commits"]
    )


def open_prs(repo: Path) -> tuple[list[OpenPr], frozenset[int]]:
    """Fetch every open PR authored by the current gh user, plus the numbers whose commits could not be fetched."""
    fields = "number,state,url,headRefName,isDraft,reviewDecision,body,headRefOid,baseRefName,title,autoMergeRequest"
    gh = _gh_installed()
    items = _pr_list(repo, "open", fields if gh else f"{fields},mergeQueueEntry")
    queued = (
        github_api.queued_numbers(repo, _gh_repo_name(repo))
        if gh and items
        else frozenset(i["number"] for i in items if i.get("mergeQueueEntry"))
    )
    with ThreadPoolExecutor() as pool:
        fetched = list(
            pool.map(lambda item: _pr_commits_or_none(repo, item["number"]), items)
        )
    pairs = list(zip(items, fetched, strict=True))
    prs = [
        OpenPr(
            pr=Pr(item["number"], item["state"], item["url"], item["isDraft"]),
            branch=item["headRefName"],
            review_decision=item["reviewDecision"] or "",
            commits=commits or (),
            body=item.get("body") or "",
            head_sha=item.get("headRefOid") or "",
            base_branch=item.get("baseRefName") or "",
            title=item.get("title") or "",
            auto_merge=bool(item.get("autoMergeRequest")) or item["number"] in queued,
        )
        for item, commits in pairs
    ]
    skipped = {item["number"] for item, commits in pairs if commits is None}
    return prs, frozenset(skipped)
