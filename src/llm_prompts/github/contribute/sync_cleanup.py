"""Per-repo sync cleanup."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
import contextlib
from functools import partial
from pathlib import Path
import subprocess
import time
from typing import Any

from ...git import main_sync, worktrees
from ...git.worktrees import WorktreeEntry
from ..branch_move import open_branch_kept
from .commands import (
    _branch_exists,
    _contains,
    _git,
    _prime_reflogs,
    _reflog,
    _refs_moved,
    first_stderr_line,
)
from .entries import _remove_worktree
from .landed import _known_landed_tips, _landed, _save_landed_tips, _squashes
from .models import BACKUP_DAYS, UNRECORDED_NAMES
from .record import checkouts
from .sync_base import _SyncBase
from .tips import _main_rows


class _SyncCleanup(_SyncBase):
    def remove_merged(self) -> None:
        for entry in list(filter(self.chosen, self.entries)):
            if not self.merged(entry) or not worktrees.belongs_to(
                self.repo, Path(entry.path)
            ):
                continue
            if reason := self.blocker(entry, self.tip(entry)):
                self.say(entry, f"merged, but {reason}; kept")
                continue
            if not self.apply:
                self.say(entry, "merged: would remove the worktree and branch")
                continue
            self.cleanup.append(
                (
                    entry,
                    "merged: removed the worktree and branch",
                    partial(self.remove_worktree_and_branch, entry),
                )
            )

    def delete_branch(self, entry: WorktreeEntry) -> None:
        if not _branch_exists(self.repo, entry.branch):
            return
        _git("branch", "-D", entry.branch, repo=self.repo)
        _refs_moved()

    def remove_worktree_and_branch(self, entry: WorktreeEntry) -> None:
        _remove_worktree(self.repo, Path(entry.path))
        self.delete_branch(entry)

    def finish_cleanup(self) -> None:
        """Remove the merged entries main no longer needs, once its rebuild has succeeded, keeping the record of each whose copy is still on main."""
        done: set[str] = set()
        for entry, message, action in self.cleanup:
            if entry.branch in done:
                continue
            done.add(entry.branch)
            try:
                action()
            except subprocess.CalledProcessError as error:
                print(f"{self.label}kept {entry.branch}: {first_stderr_line(error)}")
                continue
            if not self.copy_on_main(entry):
                self.entries.remove(entry)
            self.say(entry, message)
        self.cleanup = []

    def copy_on_main(self, entry: WorktreeEntry) -> bool:
        """Return whether a main commit ahead of the base main follows has the identity saved when ``entry`` was copied."""
        return any(
            f"{at}\t{subject}" == entry.copied
            for _, at, subject in _main_rows(self.repo, self.main_base)
        )

    def open_entries(self) -> list[WorktreeEntry]:
        """Return the unmerged entries whose branches exist."""
        return [
            e
            for e in self.entries
            if not self.merged(e) and _branch_exists(self.repo, e.branch)
        ]

    def merged(self, entry: WorktreeEntry) -> bool:
        pr = self.prs.get(entry.pr) if entry.pr is not None else None
        return pr is not None and pr.state == "MERGED"

    def forget_gone(self) -> None:
        """Drop entries with no worktree, deleting the branch of a merged one that holds nothing new.

        A merged entry with a branch to delete goes once main is rebuilt, and one with a copy on main stays.
        """
        checked_out = {c.branch: c.path for c in checkouts(self.repo)}
        for entry in list(filter(self.chosen, self.entries)):
            if path := (
                checked_out.get(entry.branch)
                or checked_out.get(self.remote_name(entry))
                or (
                    entry.path
                    if open_branch_kept(
                        self.repo,
                        entry.branch,
                        pr.state if (pr := self.prs.get(entry.pr or 0)) else None,
                    )
                    else None
                )
            ):
                self.update(entry, path=str(path))
                continue
            if entry.branch in {c.branch for c in checkouts(self.repo, live=False)}:
                self.say(
                    entry,
                    f"{entry.path} is no worktree of this repo, but git still registers it; forgotten, branch {entry.branch} kept",
                )
            elif (
                self.merged(entry)
                and _branch_exists(self.repo, entry.branch)
                and self.tip(entry) == self.prs[entry.pr or 0].head_sha
            ):
                message = "merged: worktree is gone; branch deleted"
                if self.apply:
                    self.cleanup.append(
                        (
                            entry,
                            message,
                            partial(self.delete_branch, entry),
                        )
                    )
                    continue
                self.say(entry, message)
            elif self.merged(entry) and self.copy_on_main(entry):
                self.say(
                    entry, "merged: worktree is gone; kept while its copy is on main"
                )
                continue
            else:
                self.say(entry, "worktree is gone; forgotten")
            self.entries.remove(entry)

    def prune(self, doomed: Mapping[str, tuple[str, str]]) -> None:
        """Delete each ref of ``doomed`` in one transaction, or only name them without ``apply``.

        ``doomed`` maps each full ref name to its tip and why it goes. git keeps a ref that moved off its tip.
        """
        if not doomed:
            return
        names = [ref.removeprefix("refs/heads/") for ref in doomed]
        if not self.apply:
            more = ", ..." if len(names) > UNRECORDED_NAMES else ""
            print(
                f"{self.label}would delete {len(names)} landed or stale ref(s):"
                f" {', '.join(names[:UNRECORDED_NAMES])}{more}"
            )
            return
        done = main_sync.run_git(
            self.repo,
            "update-ref",
            "--stdin",
            input="".join(f"delete {ref} {tip}\n" for ref, (tip, _) in doomed.items()),
        )
        _refs_moved()
        for (ref, (tip, reason)), name in zip(doomed.items(), names):
            kind = "ref" if name == ref else "branch"
            if done.returncode:
                print(f"{self.label}kept {name}: {done.stderr.strip()}")
            else:
                print(f"{self.label}{name}: {reason}; {kind} deleted at {tip}")

    def busy_branches(self) -> set[str]:
        """Return the branches a worktree has checked out or is rebasing or bisecting."""
        busy = {
            line.removeprefix("branch refs/heads/")
            for line in _git(
                "worktree", "list", "--porcelain", repo=self.repo
            ).splitlines()
            if line.startswith("branch refs/heads/")
        }
        common = Path(
            _git(
                "rev-parse",
                "--path-format=absolute",
                "--git-common-dir",
                repo=self.repo,
            )
        )
        for gitdir in [common, *(common / "worktrees").glob("*")]:
            for name in (
                "rebase-merge/head-name",
                "rebase-apply/head-name",
                "BISECT_START",
            ):
                with contextlib.suppress(OSError):
                    busy.add(
                        (gitdir / name)
                        .read_text(encoding="utf-8")
                        .strip()
                        .removeprefix("refs/heads/")
                    )
        return busy

    def remote_owns_pr_refs(self) -> bool:
        """Return whether a remote named ``pr`` exists or a fetch refspec writes ``refs/remotes/pr/``."""
        fetches = main_sync.run_git(
            self.repo, "config", "--get-regexp", r"^remote\..*\.(fetch|url)$"
        ).stdout.splitlines()
        return any(
            line.startswith("remote.pr.") or ":refs/remotes/pr/" in line
            for line in fetches
        )

    def prune_landed(self, recorded: Collection[str]) -> None:
        """Delete what no worktree or ``recorded`` branch needs: branches other than the base's with own commits that landed on the base, ``backup/`` branches on it unmoved for ``BACKUP_DAYS``, and the ``refs/remotes/pr/`` refs no remote owns."""
        skipped = {
            f"refs/heads/{name}" for name in (*recorded, self.base.split("/", 1)[1])
        }
        rows = [
            row
            for row in _git(
                "for-each-ref",
                "--format=%(refname)%09%(objectname)",
                "refs/heads/",
                "refs/remotes/pr/",
                repo=self.repo,
            ).splitlines()
            if row.split("\t", 1)[0] not in skipped
        ]
        if not rows:
            return
        kept = self.busy_branches()
        owned = any(row.startswith("refs/remotes/") for row in rows) and (
            self.remote_owns_pr_refs()
        )
        since = time.time() - BACKUP_DAYS * 86400
        doomed: dict[str, tuple[str, str]] = {}
        branches: list[tuple[str, str]] = []
        for ref, tip in (row.split("\t", 1) for row in rows):
            branch = ref.removeprefix("refs/heads/")
            if ref.startswith("refs/remotes/"):
                if not owned:
                    doomed[ref] = (tip, "no remote owns it")
            elif branch in kept:
                continue
            elif not branch.startswith("backup/"):
                branches.append((tip, branch))
            elif self.kept_on_error(self.old_backup, branch, branch, since):
                doomed[ref] = (tip, f"older than {BACKUP_DAYS} days and on {self.base}")
        if branches:
            tips = {branch: tip for tip, branch in branches}
            for branch in self.landed_branches(branches):
                doomed[f"refs/heads/{branch}"] = (
                    tips[branch],
                    f"landed on {self.base}",
                )
        self.prune(doomed)

    def landed_branches(self, branches: Sequence[tuple[str, str]]) -> list[str]:
        """Return the branches of the ``(tip, branch)`` pairs in ``branches`` with own commits whose content landed on the base."""
        base_sha = _git("rev-parse", self.base, repo=self.repo)
        known, missing = _known_landed_tips(self.repo, base_sha)
        _prime_reflogs(self.repo, [f"refs/heads/{branch}" for _, branch in branches])
        # shortcut: an expired or disabled reflog keeps a fast-forward-landed branch, upgrade if old landed branches pile up.
        own = [
            (tip, branch)
            for tip, branch in branches
            if len(_reflog(self.repo, f"refs/heads/{branch}")) > 1
            or not _contains(self.repo, tip, self.base)
        ]
        known |= {tip for tip, _ in own if _contains(self.repo, tip, self.base)}
        unknown = [(tip, branch) for tip, branch in own if tip not in known | missing]
        found: set[str] = set()
        if unknown:
            check = partial(
                _landed, self.repo, self.base, _squashes(self.repo, self.base)
            )
            names = [branch for _, branch in unknown]
            with ThreadPoolExecutor() as pool:
                hits = pool.map(partial(self.kept_on_error, check), names, names)
            done = list(hits)
            found = {tip for (tip, _), hit in zip(unknown, done) if hit}
            missing |= {tip for (tip, _), hit in zip(unknown, done) if hit is False}
        _save_landed_tips(self.repo, base_sha, known | found, missing)
        return [branch for tip, branch in own if tip in known | found]

    def kept_on_error(
        self, check: Callable[..., bool], branch: str, *args: Any
    ) -> bool | None:
        """Return ``check(*args)``, or say ``branch`` is kept and return None when git fails."""
        try:
            return check(*args)
        except subprocess.CalledProcessError as error:
            print(f"{self.label}kept {branch}: {first_stderr_line(error)}")
            return None

    def old_backup(self, branch: str, since: float) -> bool:
        """Return whether ``branch`` last moved before ``since`` and the base holds it."""
        moved = _git(
            "log", "-g", "-1", "--date=unix", "--format=%gd", branch, repo=self.repo
        )
        return bool(
            moved
            and int(moved[moved.rfind("{") + 1 : -1]) < since
            and _contains(self.repo, branch, self.base)
        )
