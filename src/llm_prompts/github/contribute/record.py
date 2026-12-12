"""Sync options, checkouts and record edits."""

from __future__ import annotations

from collections.abc import Callable, Sequence
import graphlib
from pathlib import Path
import subprocess
from typing import NamedTuple

from ...git import worktrees
from ...git.worktrees import (
    RECORD_HINT as _RECORD_HINT,
    Link,
    WorktreeEntry,
)
from ..pr_title import title_problem
from .commands import _git_cached, first_stderr_line
from .models import _PR_SPEC, Node, Target
from .prs import pr_states


class SyncOptions(NamedTuple):
    """What a ``sync`` run was asked to do."""

    apply: bool = False
    branch: str | None = None
    forget: str | None = None
    ready: str | None = None
    local: str | None = None
    rescan: bool = False
    depends_on: tuple[str, str] | None = None
    no_depends_on: tuple[str, str] | None = None
    why: tuple[str, str] | None = None
    title: tuple[str, str] | None = None
    only: str | None = None
    reviewed: tuple[str, ...] = ()

    @property
    def record_edits(self) -> int:
        """How many record-edit flags the run was given."""
        return sum(
            map(
                bool,
                (
                    self.branch,
                    self.forget,
                    self.ready,
                    self.local,
                    self.depends_on,
                    self.no_depends_on,
                    self.why,
                    self.title,
                    self.reviewed,
                ),
            )
        )

    @property
    def edits_record(self) -> bool:
        """Whether the run only edits the record, with no network call."""
        return self.record_edits > 0


class Checkout(NamedTuple):
    """A branch checked out in a worktree of a repo."""

    path: Path
    branch: str


def _repo_key(repo: Path) -> str:
    return str(repo.expanduser().resolve())


def checkouts(repo: Path, live: bool = True) -> list[Checkout]:
    """List the branches checked out in ``repo``'s linked worktrees that still belong to it, or all of them without ``live``."""
    found: list[Checkout] = []
    path: Path | None = None
    for line in _git_cached(repo, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            path = Path(line.removeprefix("worktree ")).resolve()
        elif line.startswith("branch refs/heads/") and path is not None:
            found.append(Checkout(path, line.removeprefix("branch refs/heads/")))
    return [
        c
        for c in found
        if c.path != repo.resolve() and (not live or worktrees.belongs_to(repo, c.path))
    ]


def _record_branch(
    tool: str, repo: Path, entries: list[WorktreeEntry], branch: str
) -> str:
    key = _repo_key(repo)
    if any(e.repo == key and e.branch == branch for e in entries):
        return f"{branch}: already recorded"
    checkout = next((c for c in checkouts(repo) if c.branch == branch), None)
    if checkout is None:
        raise LookupError(f"{branch}: no worktree has this branch checked out")
    entries.append(WorktreeEntry(key, branch, str(checkout.path), None, None, None))
    return f"{branch}: recorded, local only until: llm-prompts contribute sync --tool {tool} --ready {branch}"


def _entry_edit(
    repo: Path,
    entries: list[WorktreeEntry],
    branch: str,
    edit: Callable[[WorktreeEntry], WorktreeEntry | None],
    done: str,
) -> str:
    key = _repo_key(repo)
    for index, entry in enumerate(entries):
        if entry.repo == key and entry.branch == branch:
            changed = edit(entry)
            if changed is None:
                del entries[index]
            else:
                entries[index] = changed
            return f"{branch}: {done}"
    raise LookupError(f"{branch}: not recorded{_RECORD_HINT}")


def _find(
    entries: Sequence[WorktreeEntry], key: str, branch: str
) -> WorktreeEntry | None:
    return next((e for e in entries if (e.repo, e.branch) == (key, branch)), None)


def _spec_target(tools: Sequence[Target], spec: str) -> tuple[str, str]:
    """Return the repo key and branch a ``TOOL:BRANCH`` spec names."""
    tool, _, branch = spec.partition(":")
    repo = next((r for name, r, _ in tools if name == tool), None)
    if repo is None or not branch:
        raise LookupError(f"{spec}: not a TOOL:BRANCH of a locally cloned tool")
    return _repo_key(repo), branch


def _link_branches(
    repo: Path,
    entries: list[WorktreeEntry],
    tools: Sequence[Target],
    branch: str,
    spec: str,
) -> str:
    """Record that ``branch`` depends on the ``TOOL:BRANCH`` or ``owner/repo#N`` named by ``spec``."""
    pr_ref = _PR_SPEC.fullmatch(spec) is not None
    lower_key, lower_branch = ("", "") if pr_ref else _spec_target(tools, spec)
    if lower_key == _repo_key(repo):
        raise LookupError(
            f"{spec} is in the same repo: put {branch}'s change in {lower_branch}'s worktree"
        )
    if not pr_ref and _find(entries, lower_key, lower_branch) is None:
        raise LookupError(f"{spec}: not recorded{_RECORD_HINT}")
    dependent = _find(entries, _repo_key(repo), branch)
    if dependent is None:
        raise LookupError(f"{branch}: not recorded{_RECORD_HINT}")
    if dependent.pr is not None and not pr_ref:
        raise LookupError(
            f"{branch} already has PR #{dependent.pr}; links must be added before sync opens it"
        )
    if dependent.pr is not None and not _is_draft(repo, dependent.pr):
        raise LookupError(
            f"PR #{dependent.pr} is not a draft; links to a PR must be added while it is a draft"
        )
    link = Link(lower_key, lower_branch, spec if pr_ref else "")
    if any(_same_link(k, link) for k in dependent.depends_on):
        raise LookupError(f"{branch} already depends on {spec}")
    if not pr_ref and _has_cycle(entries, dependent, link):
        raise LookupError(f"{spec}: {branch} would make a cycle")
    return _entry_edit(
        repo,
        entries,
        branch,
        lambda e: e._replace(depends_on=(*e.depends_on, link)),
        f"depends on {spec}",
    )


def _is_draft(repo: Path, number: int) -> bool:
    """Return whether PR ``number`` is a draft, raising LookupError when GitHub cannot say."""
    try:
        pr = pr_states(repo, [number]).get(number)
    except subprocess.CalledProcessError as error:
        reason = first_stderr_line(error)
    else:
        if pr is not None:
            return pr.is_draft
        reason = "GitHub did not return it"
    raise LookupError(f"PR #{number} draft state not checked ({reason})")


def _without_link(entry: WorktreeEntry, link: Link) -> WorktreeEntry:
    """Return ``entry`` without ``link``; a ref sync wrote into a PR body is kept to be taken out again."""
    written = (link.ref,) if entry.pr is not None and link.ref else ()
    return entry._replace(
        depends_on=tuple(old for old in entry.depends_on if old != link),
        dropped_refs=(*entry.dropped_refs, *written),
    )


def _unlink_branches(
    repo: Path,
    entries: list[WorktreeEntry],
    tools: Sequence[Target],
    branch: str,
    spec: str,
) -> str:
    """Remove the link from ``branch`` to the ``TOOL:BRANCH`` or ``owner/repo#N`` named by ``spec``."""
    wanted = (
        Link("", "", spec)
        if _PR_SPEC.fullmatch(spec)
        else Link(*_spec_target(tools, spec))
    )
    dependent = _find(entries, _repo_key(repo), branch)
    link = next(
        (
            old
            for old in (dependent.depends_on if dependent else ())
            if _same_link(old, wanted)
        ),
        None,
    )
    if link is None:
        raise LookupError(f"{branch} does not depend on {spec}")
    return _entry_edit(
        repo,
        entries,
        branch,
        lambda e: _without_link(e, link),
        f"no longer depends on {spec}",
    )


def _same_link(a: Link, b: Link) -> bool:
    """Whether two links name the same branch, or the same PR when they name no branch."""
    return (a.repo, a.branch) == (b.repo, b.branch) and (
        bool(a.branch) or a.ref == b.ref
    )


def _dependency_graph(entries: Sequence[WorktreeEntry]) -> dict[Node, set[Node]]:
    return {
        (e.repo, e.branch): {(link.repo, link.branch) for link in e.depends_on}
        for e in entries
    }


def _has_cycle(
    entries: Sequence[WorktreeEntry], dependent: WorktreeEntry, link: Link
) -> bool:
    graph = _dependency_graph(entries)
    graph[(dependent.repo, dependent.branch)].add((link.repo, link.branch))
    try:
        graphlib.TopologicalSorter(graph).prepare()
    except graphlib.CycleError:
        return True
    return False


def _dependencies_first(
    targets: Sequence[Target], entries: Sequence[WorktreeEntry]
) -> list[Target]:
    """Return ``targets`` with each tool after the tools its entries depend on, or as given when they depend on each other."""
    by_key = {_repo_key(target[1]): target for target in targets}
    graph = {
        key: {
            link.repo
            for e in entries
            if e.repo == key
            for link in e.depends_on
            if link.repo in by_key and link.repo != key
        }
        for key in by_key
    }
    try:
        return [by_key[key] for key in graphlib.TopologicalSorter(graph).static_order()]
    except graphlib.CycleError:
        return list(targets)


def _title_edit(
    repo: Path, entries: list[WorktreeEntry], branch: str, title: str
) -> str:
    if problem := title_problem(repo, title):
        raise LookupError(problem)
    return _entry_edit(
        repo, entries, branch, lambda e: e._replace(title=title), "title recorded"
    )


def edit_record(
    tool: str,
    repo: Path,
    entries: list[WorktreeEntry],
    options: SyncOptions,
    tools: Sequence[Target] = (),
) -> str:
    """Apply the record edit ``options`` asks for to ``entries`` and describe it."""
    if options.depends_on is not None:
        return _link_branches(repo, entries, tools, *options.depends_on)
    if options.no_depends_on is not None:
        return _unlink_branches(repo, entries, tools, *options.no_depends_on)
    if options.why is not None:
        branch, why = options.why
        return _entry_edit(
            repo, entries, branch, lambda e: e._replace(why=why), "why recorded"
        )
    if options.title is not None:
        return _title_edit(repo, entries, *options.title)
    if options.reviewed:
        return "\n".join(
            _entry_edit(
                repo,
                entries,
                branch,
                lambda e: e._replace(reviewed=True),
                "reviewed: sync opens its PR ready for review",
            )
            for branch in options.reviewed
        )
    if options.branch is not None:
        return _record_branch(tool, repo, entries, options.branch)
    if options.forget is not None:
        return _entry_edit(repo, entries, options.forget, lambda _: None, "forgotten")
    if options.ready is not None:
        return _entry_edit(
            repo,
            entries,
            options.ready,
            lambda e: e._replace(ready=True),
            "ready: sync may push it and open its PR",
        )
    if options.local is not None:
        return _entry_edit(
            repo,
            entries,
            options.local,
            lambda e: e._replace(ready=False),
            "local only: sync will not push it",
        )
    raise AssertionError("no record edit asked for")
