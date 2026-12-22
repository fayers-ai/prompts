"""Per-repo sync state."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
import subprocess
from typing import TYPE_CHECKING, Any

from ...git import main_sync
from ...git.worktrees import Link, WorktreeEntry
from ..branch_move import move_branch
from ..state.pull_requests import PrState as PrState
from .body import contribute_branch, push_remote
from .commands import (
    _commit_shas,
    _contains,
    _git,
    _git_network,
    _heads,
    _pr_list,
    _refs,
    _refs_moved,
    _track,
)
from .entries import _with_ref
from .landed import base_ref
from .models import Commit
from .prs import _commit_of, pr_states
from .record import _find, _repo_key
from .skip import _skip_reason


class _SyncBase:
    if TYPE_CHECKING:

        def open_entries(self) -> list[WorktreeEntry]: ...

    def __init__(
        self,
        repo: Path,
        entries: list[WorktreeEntry],
        apply: bool,
        login: str,
        others: Sequence[WorktreeEntry] = (),
        tool: str = "NAME",
        label: str = "",
        ready_only: bool = False,
        selected: str | None = None,
    ) -> None:
        _refs_moved()
        self.selected = selected
        self.tool = tool
        self.ready_only = ready_only
        self.label = label
        self.repo = repo
        self.others = others
        self.apply = apply
        self.login = login
        self.entries = list(entries)
        self.status = 0
        self.branch_gone = False
        self.base = base_ref(repo)
        self.main_base = (
            main_sync.UPSTREAM if main_sync.UPSTREAM in _refs(repo) else self.base
        )
        self.track()
        self.remote_heads: dict[str, str] = {}
        self.prs: dict[int, PrState] = {}
        self._remote: tuple[str, bool] | None = None
        self.landed: list[str] = []
        self.cleanup: list[tuple[WorktreeEntry, str, Callable[[], None]]] = []

    def chosen(self, entry: WorktreeEntry) -> bool:
        """Return whether the run may act on ``entry``: every entry, or only the selected branch."""
        return self.selected in (None, entry.branch)

    def track(self) -> None:
        _track(self.repo, self.entries, (self.base, self.main_base))

    def remote(self) -> tuple[str, bool]:
        if self._remote is None:
            self._remote = push_remote(self.repo, fork=self.apply)
        return self._remote

    def remote_name(self, entry: WorktreeEntry) -> str:
        """Return the branch name the entry has on the remote: its PR's head, else under ``<login>/contribute/``."""
        pr = self.prs.get(entry.pr) if entry.pr is not None else None
        if pr is not None and pr.head_ref:
            return pr.head_ref
        return contribute_branch(self.login, entry.branch)

    def say(self, entry: WorktreeEntry, message: str) -> None:
        print(f"{self.label}{entry.branch}: {message}")

    def fail(self, entry: WorktreeEntry, message: str) -> None:
        self.say(entry, message)
        self.status = 1

    def update(self, entry: WorktreeEntry, **changes: Any) -> WorktreeEntry:
        updated = entry._replace(**changes)
        self.entries[self.entries.index(entry)] = updated
        return updated

    def dependency(self, link: Link) -> WorktreeEntry | None:
        return _find([*self.entries, *self.others], link.repo, link.branch)

    def with_refs(self, entry: WorktreeEntry) -> tuple[WorktreeEntry, Link | None]:
        """Return ``entry`` with every link's ref filled in, and the first link whose dependency has no PR.

        A same-repo link is dropped: the entry is only published once that dependency has merged.
        """
        links = tuple(
            _with_ref(link, self.dependency(link))
            for link in entry.depends_on
            if link.repo != _repo_key(self.repo)
        )
        waiting = next((link for link in links if not link.ref), None)
        return self.update(entry, depends_on=links), waiting

    def tip(self, entry: WorktreeEntry) -> str:
        return _heads(self.repo)[entry.branch]

    def skip_reason(self, entry: WorktreeEntry, ref: str) -> str | None:
        """Return why ``ref`` is not copied or pushed, or None when it has commits on the entry's floor."""
        return _skip_reason(self.repo, self.base, entry, ref, self.open_entries())

    def commits(self, entry: WorktreeEntry, ref: str) -> list[Commit]:
        """Return the entry's own commits on its base, oldest first."""
        shas = _commit_shas(self.repo, self.base, ref)
        changing = [sha for sha in shas if not self._is_empty(sha)]
        return [_commit_of(self.repo, sha) for sha in changing or shas]

    def _is_empty(self, sha: str) -> bool:
        """Return whether ``sha`` changes nothing, as a bot commit whose change already landed does."""
        trees = _git("rev-parse", f"{sha}^{{tree}}", f"{sha}^^{{tree}}", repo=self.repo)
        first, _, second = trees.partition("\n")
        return first == second

    def observe(self) -> None:
        self.find_ended_prs()
        self.observe_prs()
        pushed = [
            e
            for e in self.entries
            if self.chosen(e) and (e.pr is not None or e.remote_head)
        ]
        if pushed:
            remote, _ = self.remote()
            refs = [f"refs/heads/{self.remote_name(e)}" for e in pushed]
            listing = _git_network("ls-remote", remote, *refs, repo=self.repo)
            self.remote_heads = {
                ref.removeprefix("refs/heads/"): sha
                for sha, _, ref in (row.partition("\t") for row in listing.splitlines())
            }
            if self.remote_heads:
                specs = [
                    f"+refs/heads/{b}:refs/remotes/{remote}/{b}"
                    for b in self.remote_heads
                ]
                _git_network("fetch", "--quiet", remote, *specs, repo=self.repo)

    def find_ended_prs(self) -> None:
        """Record on each entry with no PR the newest merged or closed PR of its branch that its tip holds."""
        if not any(e.pr is None for e in filter(self.chosen, self.entries)):
            return
        items = _pr_list(self.repo, "all", "number,headRefName,headRefOid,state")
        live = {i["headRefName"] for i in items if i["state"] == "OPEN"}
        ended = {
            i["headRefName"]: i for i in reversed(items) if i["headRefName"] not in live
        }
        for entry in list(filter(self.chosen, self.entries)):
            found = ended.get(self.remote_name(entry)) or ended.get(entry.branch)
            if entry.pr is None and found and self.holds(entry, found["headRefOid"]):
                self.update(entry, pr=found["number"])

    def holds(self, entry: WorktreeEntry, sha: str) -> bool:
        """Return whether ``entry``'s tip is ``sha`` or has it in its history."""
        try:
            return _contains(self.repo, sha, self.tip(entry))
        except (KeyError, subprocess.CalledProcessError):
            return False

    def observe_prs(self) -> None:
        numbers = [e.pr for e in self.entries if e.pr is not None]
        if numbers:
            self.prs = pr_states(self.repo, numbers)
            _refs_moved()
            for entry in list(self.entries):
                if self.chosen(entry) and (pr := self.prs.get(entry.pr or 0)):
                    if pr.state == "CLOSED":
                        self.say(entry, f"PR #{entry.pr} is closed; forgotten")
                        self.entries.remove(entry)
                    else:
                        self.update(entry, pr_state=pr.state)

    def relation(self, entry: WorktreeEntry) -> str:
        """Compare the worktree tip with the remote branch: none, pull, push, force or diverged."""
        tip, head = self.tip(entry), self.remote_heads.get(self.remote_name(entry))
        if head is None or head == tip:
            return "none"
        if _contains(self.repo, tip, head):
            return "pull"
        if _contains(self.repo, head, tip):
            return "push"
        if entry.remote_head == head:
            return "force"
        return "pull" if entry.remote_head == tip else "diverged"

    def pull(self, entry: WorktreeEntry) -> WorktreeEntry:
        name = self.remote_name(entry)
        head = self.remote_heads[name]
        remote, _ = self.remote()
        reason = self.skip_reason(entry, f"refs/remotes/{remote}/{name}")
        if reason is not None:
            self.say(entry, f"skipped: the remote branch has {reason}")
            return entry
        if not self.apply:
            self.say(entry, "would pull the remote branch into the worktree")
            return entry
        done = move_branch(self.repo, entry.branch, entry.path, head, "--keep")
        _refs_moved()
        if done.returncode != 0:
            self.fail(entry, f"not pulled ({done.stderr.strip()})")
            return entry
        self.say(entry, "pulled the remote branch into the worktree")
        return self.update(entry, remote_head=head)

    def blocker(self, entry: WorktreeEntry, tip: str) -> str | None:
        """Return why a merged worktree must stay, or None when it holds nothing the PR lacks."""
        if tip != self.prs[entry.pr or 0].head_sha:
            return "the branch has commits the PR lacks"
        if _git("status", "--porcelain", repo=Path(entry.path)):
            return "the worktree has uncommitted changes"
        if Path.cwd().resolve().is_relative_to(Path(entry.path).resolve()):
            return "it is the current directory"
        if {
            line.split()[0]
            for line in _git(
                "stash", "list", "--format=%P", repo=self.repo
            ).splitlines()
        } & set(_git("rev-list", f"{self.base}..{tip}", repo=self.repo).split()):
            return "a stash is based on the branch"
        return None
