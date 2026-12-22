"""Per-repo sync copying."""

from __future__ import annotations

from collections import Counter
import graphlib
import subprocess
from typing import TYPE_CHECKING

from ...git import main_sync, reset_upstream
from ...git.replay import rebuild
from ...git.worktrees import WorktreeEntry
from .commands import (
    _branch_exists,
    _commit_identity,
    _contains,
    _git,
    _git_network,
    _refs_moved,
    first_stderr_line,
)
from .copies import _held_copies, _main_changes
from .label.labelled import mark_ready_labelled
from .landed import fetch_base, stale_main_warning
from .prs import pr_states
from .record import _repo_key
from .sync_cleanup import _SyncCleanup
from .tips import (
    AmbiguousCopy,
    Tip,
    _is_commit,
    _main_rows,
    _squash_landed_numbers,
    _tips,
)
from .update import _print_warning


class _SyncCopy(_SyncCleanup):
    if TYPE_CHECKING:

        def publish(self) -> None: ...
        def adopt(self, entry: WorktreeEntry) -> WorktreeEntry: ...

    def run(self) -> tuple[int, list[WorktreeEntry]]:
        self.prepare()
        self.publish()
        return self.status, self.entries

    def prepare(self) -> tuple[int, list[WorktreeEntry]]:
        """Do every step of ``run`` before ``publish``, the steps that edit the record and local main."""
        fetch_base(self.repo, self.base.split("/", 1)[0])
        self.refresh_upstream()
        if (stale := stale_main_warning(self.repo, self.main_base)) is not None:
            _print_warning(stale)
        for entry in list(filter(self.chosen, self.entries)):
            if entry.ready and entry.pr is None:
                adopted = self.adopt(entry)
                if self.apply and adopted.reviewed and adopted.pr is not None:
                    pr = pr_states(self.repo, [adopted.pr]).get(adopted.pr)
                    mark_ready_labelled(
                        self.repo, adopted.pr, "agent", pr is None or pr.is_draft
                    )
        self.observe()
        self.landed = self.landed_copies()
        recorded = {e.branch for e in self.entries}
        self.forget_gone()
        if self.selected is None:
            self.prune_landed(recorded)
        self.remove_merged()
        for entry in filter(self.chosen, self.open_entries()):
            if (
                self.skip_reason(entry, f"refs/heads/{entry.branch}") is None
                and self.relation(entry) == "pull"
            ):
                self.pull(entry)
        if self.copy_into_main(fail_stopped=True):
            self.finish_cleanup()
        return self.status, self.entries

    def landed_copies(self) -> list[str]:
        """Return the identity of each copy whose PR merged and whose squash is on the base main follows."""
        merged = [
            entry
            for entry in filter(self.chosen, self.entries)
            if entry.copied and entry.pr is not None and self.merged(entry)
        ]
        if not merged:
            return []
        landed = _squash_landed_numbers(self.repo, self.main_base)
        return [entry.copied for entry in merged if entry.pr in landed and entry.copied]

    def copy_only(self) -> tuple[int, list[WorktreeEntry]]:
        """Copy the recorded worktrees, or only the ready ones when ``ready_only``, into main without touching a remote, a PR or a worktree."""
        if self.copyable():
            self.landed = self.landed_copies()
            self.copy_into_main()
        return self.status, self.entries

    def copyable(self) -> bool:
        """Say whether every recorded worktree can be read, printing and counting each that cannot."""
        try:
            self.observe_prs()
            self.open_entries()
        except subprocess.CalledProcessError as error:
            print(f"{self.label}PR states not read ({first_stderr_line(error)})")
            self.status = 1
        except graphlib.CycleError:
            print(f"{self.label}the recorded worktrees depend on each other")
            self.status = 1
        else:
            for entry in self.entries:
                if entry.pr is not None and entry.pr not in self.prs:
                    self.fail(entry, f"PR #{entry.pr} was not found")
                elif self.merged(entry) or _branch_exists(self.repo, entry.branch):
                    continue
                elif entry.pr is not None and self.prs[entry.pr].queued:
                    self.say(
                        entry,
                        f"PR #{entry.pr} is in the merge queue, so its gone branch "
                        "was not recreated",
                    )
                else:
                    self.branch_gone |= not self.restore_branch(entry)
        return self.status == 0

    def restore_branch(self, entry: WorktreeEntry) -> bool:
        """Recreate the gone branch of an entry with an open PR at its PR head, else at its copied tip, else fail naming the recovery step, and return whether the branch is back."""
        pr = self.prs.get(entry.pr) if entry.pr is not None else None
        head = pr.head_sha if pr else ""
        tip = next(
            (
                t
                for t in (head, entry.copied_tip or "")
                if pr and t and _is_commit(self.repo, t)
            ),
            None,
        )
        if tip is None:
            if head:
                step = (
                    f"Run `git fetch {self.base.split('/', 1)[0]} {head}`, then rerun"
                )
            else:
                step = (
                    "It has no PR. Recreate it with "
                    f"`git branch {entry.branch} {entry.copied_tip or '<sha>'}`"
                )
            self.fail(
                entry,
                f"the branch is gone. {step}, or drop the entry with `llm-prompts "
                f"contribute sync --tool {self.tool} --forget {entry.branch}`",
            )
            return False
        try:
            _git("branch", entry.branch, tip, repo=self.repo)
        except subprocess.CalledProcessError as error:
            self.fail(
                entry,
                f"the branch is gone and was not recreated at {tip[:12]} "
                f"({first_stderr_line(error)})",
            )
            return False
        finally:
            _refs_moved()
        self.say(
            entry,
            f"the branch was gone, so it was recreated at {tip[:12]}. It has no "
            "worktree, so a later sync may forget the entry",
        )
        return True

    def refresh_upstream(self) -> None:
        """Point ``UPSTREAM`` at the latest release, or at the configured ``ref``, when config lists this repo as a local source or ``UPSTREAM`` is already set."""
        from ...tools.setup import _expand, _is_local_path, read_config

        source = next(
            (
                tool
                for tool in read_config().get("tools", [])
                if _is_local_path(str(tool.get("source", "")))
                and _expand(str(tool["source"])).resolve() == self.repo.resolve()
            ),
            None,
        )
        if source is None and self.main_base != main_sync.UPSTREAM:
            return
        try:
            _git_network("fetch", "--quiet", "--tags", "--force", repo=self.repo)
        except subprocess.CalledProcessError as error:
            print(f"{self.label}upstream not fetched ({first_stderr_line(error)})")
            self.status = 1
            return
        ref = str(source.get("ref", "")) if source else ""
        moved = main_sync.point_upstream(self.repo, ref)
        _refs_moved()
        if moved:
            self.main_base = main_sync.UPSTREAM
        self.track()

    def copy_into_main(self, fail_stopped: bool = False) -> bool:
        """Return whether main is up to date, so merged entries may go. A conflict waiting for its hand resolution counts as a failure when ``fail_stopped``."""
        tips = [
            tip if self.chosen(tip.entry) else tip._replace(skipped="not selected")
            for tip in _tips(
                self.repo,
                self.base,
                [e for e in self.open_entries() if e.ready or not self.ready_only],
            )
        ]
        for tip in filter(lambda tip: self.chosen(tip.entry), tips):
            if tip.skipped is not None:
                self.say(tip.entry, f"skipped: {tip.skipped}")
        usable = [tip for tip in tips if tip.skipped is None]
        recorded = {
            e.copied: e.branch for e in self.entries if e.copied and self.merged(e)
        }
        if (
            self.apply
            and not any(e.copied for e in self.entries)
            and not _contains(self.repo, self.main_base, "refs/heads/main")
            and (reset := reset_upstream.reset_message(self.repo, self.main_base))
        ):
            _refs_moved()
            print(f"{self.label}{reset}")
        try:
            self.check_unselected_copies()
            swaps, drops, copies, adds, merged, earlier = _main_changes(
                self.repo,
                self.main_base,
                usable,
                self.landed,
                recorded,
                [
                    e.copied
                    for e in self.entries
                    if e.copied and e.repo == _repo_key(self.repo)
                ],
            )
        except AmbiguousCopy as ambiguous:
            print(f"{self.label}main not updated: {ambiguous}")
            self.status = 1
            return False
        copies |= _held_copies(self.repo, self.base, tips, copies)
        changed = {squash.tip for squash in [*swaps.values(), *adds]}
        drops = {
            *drops,
            *main_sync.empty_merged_copies(
                self.repo,
                self.main_base,
                {
                    e.copied
                    for e in self.entries
                    if e.copied and e.repo == _repo_key(self.repo) and self.chosen(e)
                },
            ),
        }
        result = main_sync.SyncResult("rebuilt")
        if self.apply and (
            swaps
            or drops
            or adds
            or merged
            or not _contains(self.repo, self.main_base, "refs/heads/main")
        ):
            result = rebuild.rebuild_local(
                self.repo,
                self.main_base,
                swaps,
                drops,
                copies,
                adds,
                merged,
                {
                    sha
                    for sha, at, subject in _main_rows(self.repo, self.main_base)
                    if f"{at}\t{subject}" in recorded
                },
                earlier,
            )
            _refs_moved()
            if result.mode == "failed" or (
                not result.skipped and result.mode == "stopped"
            ):
                print(f"{self.label}main not updated: {result.detail}")
                if result.mode == "failed" or fail_stopped:
                    self.status = 1
                return False
            self.status |= rebuild.report(
                result, fail_stopped, lambda line: print(f"{self.label}{line}")
            )
        self._record_copies(usable, changed, result)
        return True

    def _record_copies(
        self, usable: list[Tip], changed: set[str], result: main_sync.SyncResult
    ) -> None:
        for tip in usable:
            if tip.commits[-1] in changed or tip.commits[0] in result.skipped:
                self.say(
                    tip.entry,
                    "not copied into main: it conflicts"
                    if tip.commits[0] in result.skipped
                    else f"{'copied' if self.apply else 'would copy'} into main",
                )
        if self.apply:
            placed = set(result.copied)
            for tip in usable:
                if tip.commits[0] in result.skipped or (
                    tip.entry.copied
                    and tip.commits[-1] in changed
                    and tip.commits[0] not in placed
                ):
                    continue
                self.update(
                    tip.entry,
                    copied=_commit_identity(self.repo, tip.commits[0]),
                    copied_tip=tip.commits[-1],
                )

    def check_unselected_copies(self) -> None:
        """Raise AmbiguousCopy when an open unselected entry's saved identity matches several main commits.

        Raises:
            AmbiguousCopy: Several main commits have an open unselected entry's saved identity.
        """
        owned = Counter(
            "\t".join(row[1:]) for row in _main_rows(self.repo, self.main_base)
        )
        for entry in self.open_entries():
            if not self.chosen(entry) and entry.copied and owned[entry.copied] > 1:
                raise AmbiguousCopy(
                    f"cannot tell which main commit is {entry.branch}'s copy;"
                    " run sync without --only"
                )
