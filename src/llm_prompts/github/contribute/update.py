"""Update and ready commands."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import json
from pathlib import Path
import shlex
import subprocess
from typing import TextIO

from ...config.settings import configured
from ...git.network import with_retries
from ...tools import repos
from ...watch.core.source import WatchError
from ...watch.sources.github_pr import GithubPrSource
from ...watch.sources.pr.blockers import merge_blockers
from .. import api as github_api
from ..pr_title import title_problem
from ..ready_wait import not_ready, note_pending, post_local_review, thread_blockers
from ..state.foreign import foreign_pr_report
from .adr import ADR_DIR, touches_adr
from .body import (
    PrBodyCheckError,
    _base_reader,
    check_pr_body,
)
from .commands import (
    _contains,
    _gh_installed,
    _gh_repo_name,
    _git_network,
    _run_with_retries,
    first_stderr_line,
)
from .landed import base_ref, fetch_base, open_prs
from .models import (
    _PR_TEMPLATE_PATH,
    OpenPr,
    Target,
    _listed_template,
)
from .ready.failure import ready_check_failure


def behind_prs(
    repo: Path, base: str, remote: str, prs: Sequence[OpenPr]
) -> list[OpenPr]:
    """Return the PRs targeting the branch ``base`` names, or another of ``prs``, whose head lacks that base, oldest number first."""
    heads = {pr.branch: pr.head_sha for pr in prs if pr.head_sha}
    candidates = [
        pr
        for pr in prs
        if pr.head_sha
        and (pr.base_branch == base.split("/", 1)[1] or pr.base_branch in heads)
    ]
    if candidates:
        _git_network(
            "fetch",
            "--quiet",
            remote,
            *dict.fromkeys(
                sha
                for pr in candidates
                for sha in (pr.head_sha, heads.get(pr.base_branch))
                if sha
            ),
            repo=repo,
        )
    return sorted(
        (
            pr
            for pr in candidates
            if not _contains(repo, heads.get(pr.base_branch, base), pr.head_sha)
        ),
        key=lambda pr: pr.pr.number,
    )


def edit_pr(repo: Path, number: int, title: str, body: str) -> None:
    """Replace the title and body of PR ``number``."""
    if _gh_installed():
        _run_with_retries(
            ["gh", "pr", "edit", str(number), "--title", title, "--body", body], repo
        )
    else:
        with_retries(partial(github_api.edit_pr, repo, number, title, body))


def mark_ready_labelled(repo: Path, number: int, tier: str, is_draft: bool) -> None:
    """Post PR ``number``'s ``local-review`` status and add its ``review:<tier>`` label, then mark it ready if it is a draft, so both are on it when it becomes ready."""
    post_local_review(repo, *github_api.base_repo(repo), number)
    label = f"{REVIEW_LABEL_PREFIX}{tier}"
    if _gh_installed():
        _run_with_retries(["gh", "pr", "edit", str(number), "--add-label", label], repo)
        if is_draft:
            _run_with_retries(["gh", "pr", "ready", str(number)], repo)
    else:
        with_retries(partial(github_api.add_label, repo, number, label))
        if is_draft:
            with_retries(partial(github_api.mark_ready, repo, number))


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


def update_pr_branch(repo: Path, number: int) -> None:
    """Rebase PR ``number``'s branch onto its base."""
    if _gh_installed():
        _run_with_retries(["gh", "pr", "update-branch", str(number), "--rebase"], repo)
    else:
        with_retries(partial(github_api.update_pr_branch, repo, number))


def _print_warning(warning: str, out: TextIO | None = None) -> None:
    for line in warning.splitlines():
        print(f"  {line}", file=out)


def _report_named(
    repo: Path,
    prs: Sequence[OpenPr],
    behind: Sequence[OpenPr],
    numbers: Collection[int],
) -> bool:
    """Print what is wrong with the PRs named in ``numbers`` and return whether one is missing."""
    open_by_number = {open_pr.pr.number: open_pr for open_pr in prs}
    behind_numbers = {open_pr.pr.number for open_pr in behind}
    for number in sorted(set(numbers) - open_by_number.keys()):
        print(foreign_pr_report(_gh_repo_name(repo), number))
    for number in sorted(set(numbers) & open_by_number.keys() - behind_numbers):
        print(
            f"#{number}: already up to date with {open_by_number[number].base_branch}"
        )
    return bool(set(numbers) - open_by_number.keys())


def _rebase_waves(
    repo: Path,
    base: str,
    remote: str,
    behind: list[OpenPr],
    wanted: set[int],
) -> dict[int, str]:
    """Rebase ``behind`` in waves, each PR after the PR it builds on, and return a line per PR number."""

    def update_one(open_pr: OpenPr) -> str:
        try:
            update_pr_branch(repo, open_pr.pr.number)
        except subprocess.CalledProcessError as error:
            return f"{open_pr.branch}: not updated ({first_stderr_line(error)})"
        return f"{open_pr.branch}: rebased onto {open_pr.base_branch} {open_pr.pr.url}"

    results: dict[int, str] = {}
    with ThreadPoolExecutor() as pool:
        while wave := [
            pr
            for pr in behind
            if pr.base_branch not in {other.branch for other in behind}
        ]:
            results.update(
                zip((pr.pr.number for pr in wave), pool.map(update_one, wave))
            )
            behind = [
                open_pr
                for open_pr in behind_prs(repo, base, remote, open_prs(repo)[0])
                if open_pr.pr.number in wanted - results.keys()
            ]
    return results


def run_update(
    repo: Path,
    apply: bool,
    numbers: Collection[int] = (),
    include_auto_merge: bool = False,
) -> int:
    """Rebase the open PRs that are behind main, or behind the PR they build on, onto it, or print the commands when not applying.

    PRs with auto-merge on are left to the rebase queue unless named in ``numbers`` or ``include_auto_merge`` is set.
    """
    base = base_ref(repo)
    remote = base.split("/", 1)[0]
    fetch_base(repo, remote)
    prs, _ = open_prs(repo)
    behind = behind_prs(repo, base, remote, prs)
    wanted = {
        open_pr.pr.number
        for open_pr in prs
        if (
            open_pr.pr.number in numbers
            if numbers
            else include_auto_merge or not open_pr.auto_merge
        )
    }
    if numbers:
        if _report_named(repo, prs, behind, numbers):
            return 1
    elif not include_auto_merge:
        for open_pr in [open_pr for open_pr in behind if open_pr.auto_merge]:
            print(
                f"#{open_pr.pr.number}: skipped, auto-merge is on so the rebase queue "
                "updates it (pass --include-auto-merge to update it)"
            )
        if behind and not wanted & {open_pr.pr.number for open_pr in behind}:
            print("nothing to update")
            return 0
    behind = [open_pr for open_pr in behind if open_pr.pr.number in wanted]
    if not behind:
        print("nothing behind main")
        return 0
    if not apply:
        print(
            "\n".join(f"gh pr update-branch {pr.pr.number} --rebase" for pr in behind)
        )
        return 0

    results = _rebase_waves(repo, base, remote, behind, wanted)
    print("\n".join(results.values()))
    return int(any("not updated" in line for line in results.values()))


REVIEW_LABEL_PREFIX = "review:"


def _remote_file(repo: Path, slug: str, path: str, query: str) -> str:
    """Return ``path`` of the GitHub repo ``slug``, read with ``query`` (a ``?ref=`` or empty for its default branch)."""
    try:
        return _run_with_retries(
            ["gh", "api", "-H", "Accept: application/vnd.github.raw"]
            + [f"repos/{slug}/contents/{path}{query}"],
            repo,
        )
    except subprocess.CalledProcessError:
        if path != _PR_TEMPLATE_PATH:
            raise
        found = _listed_template(
            lambda args: _run_with_retries(args, repo), slug, query
        )
        if found == path:
            raise
        return _remote_file(repo, slug, found, query)


def _base_or_head_reader(
    repo: Path, base: str, owner: str, name: str, number: int
) -> Callable[[str], str]:
    """Return a reader of the files on ``base`` that falls back to PR ``number``'s head, then to the default branch of the CI repo and of ``owner``'s ``.github`` repo, for one the base lacks."""
    from_base = _base_reader(repo, base)

    def read(path: str) -> str:
        try:
            return from_base(path)
        except PrBodyCheckError:
            pass
        try:
            head = _run_with_retries(
                ["gh", "pr", "view", str(number), "--repo", f"{owner}/{name}"]
                + ["--json", "headRefOid", "--jq", ".headRefOid"],
                repo,
            ).strip()
            return _remote_file(repo, f"{owner}/{name}", path, f"?ref={head}")
        except subprocess.CalledProcessError:
            pass
        try:
            return _remote_file(repo, repos.CI_REPO, path, "")
        except subprocess.CalledProcessError:
            pass
        try:
            return _remote_file(repo, f"{owner}/.github", path, "")
        except subprocess.CalledProcessError as error:
            raise PrBodyCheckError(
                f"none of base, PR head, {repos.CI_REPO} and {owner}/.github has {path}"
            ) from error

    return read


def ready_body_problem(repo: Path, owner: str, name: str, number: int) -> str:
    """Return what is wrong with PR ``number``'s body against the base branch's template and checker, or "" where it passes."""
    try:
        body = _run_with_retries(
            ["gh", "pr", "view", str(number), "--repo", f"{owner}/{name}"]
            + ["--json", "body", "--jq", ".body"],
            repo,
        )
    except subprocess.CalledProcessError as error:
        return first_stderr_line(error)
    try:
        base = base_ref(repo)
        read = _base_or_head_reader(repo, base, owner, name, number)
        report = check_pr_body(read, read(_PR_TEMPLATE_PATH), body)
    except (subprocess.CalledProcessError, OSError) as error:
        return ready_check_failure(error)
    except PrBodyCheckError as error:
        return str(error)
    return "; ".join(report.problems)


def base_problem(fields: Mapping[str, str]) -> str:
    """Return why a PR with watch ``fields`` must not auto-merge, else an empty string: its base is not the default branch."""
    base, default = fields.get("base", ""), fields.get("default_branch", "")
    if not base or not default or base == default:
        return ""
    return (
        f"its base branch {base} is not the default branch {default}, "
        f"so auto-merge would merge it into {base}. "
        f"Retarget it with: gh pr edit --base {default}"
    )


def _ready_problem(
    repo: Path, owner: str, name: str, number: int, fields: Mapping[str, str]
) -> str:
    """Return the first reason PR ``number`` must not be readied: its base, title or body, else an empty string."""
    if problem := base_problem(fields):
        return problem
    if (title := fields.get("title")) and (problem := title_problem(repo, title)):
        return problem
    return ready_body_problem(repo, owner, name, number)


def run_ready(repo: Path, number: int, tier: str, slug: str | None = None) -> int:
    """Mark PR ``number`` of ``slug`` (``owner/name``), else of ``repo``'s base repository, ready with squash auto-merge or in the merge queue, then printing which of those or merged it reads back, setting its ``review:<tier>`` label first (taking it out of the merge queue when that changes its tier), only if GitHub reports no merge conflict, it has no other ``blocked*`` label than ``blocked:dependencies`` or a possibly stale ``blocked:conflicts``, its CI has not failed, its base is the default branch, it has no unresolved review thread where the base branch rules require them resolved, and in a pi session a clean pr-review covers its head, whose ``local-review`` status it posts."""
    owner, name = slug.split("/", 1) if slug else github_api.base_repo(repo)
    try:
        fields = GithubPrSource(f"{owner}/{name}", number, None).poll()
    except WatchError as error:
        print(f"#{number}: not marked ready ({error})")
        return 1
    if fields.get("merged") == "true":
        print(f"#{number}: already merged")
        return 0
    if problem := _ready_problem(repo, owner, name, number, fields):
        print(f"#{number}: not marked ready ({problem})")
        return 1
    blocked = (
        merge_blockers(
            fields["labels"].split(","),
            fields["conflicts"] == "true",
            not (failed := fields["ci"] in {"fail", "cancelled"}),
            threads_live=True,
        )
        + post_local_review(repo, owner, name, number, fields.get("head", ""))
        + (thread_blockers(f"{owner}/{name}", number))
    )
    if blocked or failed:
        print(not_ready(number, blocked, fields["ci"], fields.get("failing", "")))
        return 1

    def pr_command(verb: str, *flags: str) -> list[str]:
        return ["gh", "pr", verb, str(number), "--repo", f"{owner}/{name}", *flags]

    try:
        tier_labels = _run_with_retries(
            ["gh", "api", f"repos/{owner}/{name}/labels", "--paginate"]
            + ["--jq", f'.[].name | select(startswith("{REVIEW_LABEL_PREFIX}"))'],
            repo,
        ).splitlines()
        if (
            tier != "human"
            and configured("design.adr_review")
            and touches_adr(repo, owner, name, number)
        ):
            tier = "human"
            print(
                f"#{number}: touches {ADR_DIR}, so it needs {REVIEW_LABEL_PREFIX}human"
            )
        label = f"{REVIEW_LABEL_PREFIX}{tier}"
        if label not in tier_labels:
            print(
                f"#{number}: not marked ready ({label} is not one of the repo's "
                f"labels: {', '.join(tier_labels) or 'none'}. "
                f"The {repos.CI_REPO} pr-automation action creates the review:* labels on its first PR run)"
            )
            return 1
        github_api.dequeue_before_relabel(
            repo,
            owner,
            name,
            number,
            fields,
            others := [other for other in tier_labels if other != label],
        )
        _run_with_retries(
            pr_command(
                "edit",
                "--add-label",
                label,
                *(["--remove-label", ",".join(others)] * bool(others)),
            ),
            repo,
        )
        _run_with_retries(pr_command("ready"), repo)
    except subprocess.CalledProcessError as error:
        print(f"#{number}: not marked ready ({first_stderr_line(error)})")
        return 1
    merge = pr_command("merge", "--auto", "--squash")
    try:
        _run_with_retries(merge, repo)
    except subprocess.CalledProcessError as error:
        print(
            f"#{number}: ready, auto-merge not enabled ({first_stderr_line(error)}). "
            f"Retry: {shlex.join(merge)}"
        )
        return 1
    print(
        f"#{number}: ready{f', {state}' if (state := github_api.merge_state(repo, owner, name, number)) else ''}"
    )
    note_pending(fields["ci"], f"{owner}/{name}", number)
    return 0


def update_targets(
    targets: Sequence[Target],
    apply: bool,
    numbers: Collection[int] = (),
    include_auto_merge: bool = False,
) -> int:
    """Update each target's behind PRs in order and return the highest status."""
    status = 0
    for name, repo, _ in targets:
        if len(targets) > 1:
            print(f"[{name}]")
        status = max(status, run_update(repo, apply, numbers, include_auto_merge))
        if len(targets) > 1:
            print()
    return status
