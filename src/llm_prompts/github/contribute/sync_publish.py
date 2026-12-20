"""Per-repo sync publishing."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
import subprocess
import tempfile
from time import perf_counter as _clock

from ...config.settings import configured
from ...git.conflict.base import base_conflict
from ...git.worktrees import Link, WorktreeEntry
from ..branch_move import move_branch
from ..state.pull_requests import (
    PrState as PrState,
    pending_warnings,
)
from .body import (
    BodyReport,
    PrBodyCheckError,
    _base_reader,
    _wanted_title,
    _with_depends,
    check_pr_body,
    empty_sections_message,
    pr_body,
    pr_template,
    refreshed_pr,
)
from .commands import _contains, _git, _refs_moved
from .issue.branch import branch_issues
from .models import _LEFTOVER_COMMENT, Commit
from .prs import (
    _open_pr_number,
    _review_block,
    _review_limit_block,
)
from .sync_push import _SyncPush
from .tips import _diff_of
from .update import edit_pr


class _SyncPublish(_SyncPush):
    def publish(self) -> None:
        for entry in filter(self.chosen, self.open_entries()):
            tip = self.tip(entry)
            if entry.ready and self.skip_reason(entry, tip) is None:
                try:
                    self.publish_one(entry, tip)
                except PrBodyCheckError as error:
                    self.fail(entry, str(error))
        if self.apply:
            for entry, warning in pending_warnings(
                self.repo,
                self.base,
                self.open_entries(),
                self.prs,
                lambda e: self.remote_heads.get(self.remote_name(e)),
            ):
                if self.chosen(entry):
                    self.say(entry, warning)

    def publish_one(self, entry: WorktreeEntry, tip: str) -> None:
        entry, waiting = self.with_refs(entry)
        if entry.pr is None and not self._can_open(entry, waiting, tip):
            return
        relation = self.relation(entry)
        pr = self.prs.get(entry.pr) if entry.pr is not None else None
        name = self.remote_name(entry)
        if self._publish_blocked(entry, relation, pr, name):
            return
        if (action := self._action(entry, tip, relation, name)) is None:
            return
        approved = pr is not None and pr.approved
        behind = bool(action) and not approved and self._needs_rebase(tip)
        if not self.apply:
            if action:
                rebase = f"rebase onto {self.base} and " if behind else ""
                self.say(entry, f"would {rebase}{action}")
            return
        self._publish_applied(entry, tip, pr, name, action, relation, behind)

    def _needs_rebase(self, tip: str) -> bool:
        """Whether ``tip`` must move onto the base: it conflicts with it, or the repo asks for up-to-date branches and it lags."""
        if _contains(self.repo, self.base, tip):
            return False
        return bool(
            configured("contribute.keep_up_to_date", self.repo)
            or base_conflict(self.repo, self.base, tip)
        )

    def _publish_applied(
        self,
        entry: WorktreeEntry,
        tip: str,
        pr: PrState | None,
        name: str,
        action: str,
        relation: str,
        behind: bool,
    ) -> None:
        approved = pr is not None and pr.approved
        remote, forked = self.remote()
        number = entry.pr
        passes: dict[str, float] = {}
        try:
            if behind:
                begun = _clock()
                tip = self.rebase(entry)
                passes["rebase"] = _clock() - begun
                if not tip:
                    return
                if name in self.remote_heads:
                    relation = "force"
            if action:
                begun = _clock()
                failure = self._push_block(
                    entry, tip, pr, name, remote, approved, action
                )
                passes["ci"] = _clock() - begun
                if failure:
                    self.fail(entry, f"not pushed, {failure}")
                    return
                begun = _clock()
                entry = self._push(entry, tip, name, remote, relation)
                passes["push"] = _clock() - begun
            if number is None:
                entry, number, adopted = self._open_new(entry, tip, name, forked)
                pr = self._announce_opened(entry, number, adopted, pr)
            else:
                pr = self._announce_pushed(entry, tip, pr, action, approved)
            if pr is not None:
                self.settle_body(
                    entry, pr._replace(is_draft=pr.is_draft or action == "push"), tip
                )
        except subprocess.CalledProcessError as error:
            self.fail(
                entry, self._push_failure(error, entry, number, tip, remote, name)
            )
        finally:
            if passes:
                took = ", ".join(f"{k} {v:.1f}s" for k, v in passes.items())
                self.say(entry, f"passes took {took}")

    def _rebase_only(self, tip: str, name: str) -> bool:
        """Return whether ``tip`` and the remote branch ``name`` carry the same patch on their own merge bases with the base."""
        head = self.remote_heads[name]
        try:
            patches = [
                _diff_of(
                    self.repo, sha, _git("merge-base", self.base, sha, repo=self.repo)
                ).patch_id
                for sha in (tip, head)
            ]
        except (subprocess.CalledProcessError, KeyError):
            return False
        return patches[0] == patches[1]

    def _action(
        self, entry: WorktreeEntry, tip: str, relation: str, name: str
    ) -> str | None:
        """Return what publishing ``entry`` pushes, or None after failing it for want of a review."""
        if (
            relation == "force"
            and entry.pr is not None
            and self._rebase_only(tip, name)
        ):
            self.say(
                entry,
                f"left alone, only a rebase onto {self.base} separates it from the remote branch",
            )
            return None
        kind = "PR ready for review" if self.opens_ready(entry) else "draft PR"
        if entry.pr is None and name not in self.remote_heads:
            action = f"push and open a {kind}"
        elif relation in ("push", "force"):
            action = "push"
        else:
            action = ""
        unreviewed = action and _review_block(self.repo, entry.branch)
        if unreviewed:
            self.fail(entry, f"not pushed, {unreviewed}")
            return None
        return action

    def _can_open(self, entry: WorktreeEntry, waiting: Link | None, tip: str) -> bool:
        """Return whether ``entry``, which has no PR yet, may open one now, saying why not."""
        if waiting is not None:
            self.say(entry, f"waiting: {waiting.branch} has no PR yet")
            return False
        return not self.unfilled(entry, self.commits(entry, tip))

    def _publish_blocked(
        self, entry: WorktreeEntry, relation: str, pr: PrState | None, name: str
    ) -> bool:
        """Return whether ``entry`` is left alone or fails before any push, saying why."""
        if relation == "diverged":
            self.say(entry, "diverged from the remote branch; left alone")
            return True
        if pr is not None and pr.state != "OPEN":
            self.say(entry, f"PR #{entry.pr} is {pr.state.lower()}; left alone")
            return True
        block = _review_limit_block(self.repo, name) if entry.pr is None else None
        if block:
            self.fail(entry, f"not opened, {block}")
        return bool(block)

    def rebase(self, entry: WorktreeEntry) -> str:
        """Rebase ``entry``'s branch onto the base in a scratch worktree, move its worktree there keeping uncommitted edits, and return the new tip, or "" after a step that stopped."""
        step = f"the rebase onto {self.base}"
        with tempfile.TemporaryDirectory(prefix="contribute-rebase-") as scratch:
            work = Path(scratch) / "rebase"
            _git(
                "worktree",
                "add",
                "--quiet",
                "--detach",
                str(work),
                self.tip(entry),
                repo=self.repo,
            )
            try:
                done = subprocess.run(
                    ["git", "-C", str(work), "rebase", "--quiet", self.base],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if done.returncode == 0:
                    step = f"moving {entry.path} to the rebased tip"
                    done = move_branch(
                        self.repo,
                        entry.branch,
                        entry.path,
                        _git("rev-parse", "HEAD", repo=work),
                        "--quiet",
                        "--keep",
                    )
            finally:
                _git("worktree", "remove", "--force", str(work), repo=self.repo)
        _refs_moved()
        if done.returncode == 0:
            return self.tip(entry)
        reason = (done.stderr or done.stdout).strip().splitlines()
        self.fail(
            entry,
            f"not pushed, {step} stopped ({reason[0] if reason else 'no output'})",
        )
        return ""

    def adopt(self, entry: WorktreeEntry) -> WorktreeEntry:
        """Record the open PR already on ``entry``'s branch, if any."""
        number = _open_pr_number(self.repo, self.remote_name(entry))
        if number is None:
            number = _open_pr_number(self.repo, entry.branch)
        if number is None:
            return entry
        return self.update(entry, pr=number, pr_state="OPEN", synced_title="")

    def unfilled(self, entry: WorktreeEntry, commits: Sequence[Commit]) -> bool:
        """Say which required PR sections ``entry``'s PR would leave empty, and return whether any."""
        template = pr_template(self.repo, self.base)
        report = self.check_body(
            template,
            pr_body(template, commits, (), entry.why, branch_issues(entry.branch)),
        )
        if report.unfilled:
            self.fail(
                entry, f"not opened, {self.empty_message(entry, report.unfilled)}"
            )
        elif report.leftover_comment:
            self.fail(entry, f"not opened, PR body has a {_LEFTOVER_COMMENT}")
        return bool(report.problems)

    def check_body(self, template: str, body: str) -> BodyReport:
        return check_pr_body(_base_reader(self.repo, self.base), template, body)

    def empty_message(self, entry: WorktreeEntry, missing: Sequence[str]) -> str:
        return empty_sections_message(missing, self.tool, entry.branch)

    def settle_body(self, entry: WorktreeEntry, pr: PrState, tip: str) -> None:
        """Refresh a draft PR's title and body, or name a non-draft one whose Depends on lines are out of date."""
        if pr.is_draft:
            self.refresh(entry, pr, tip)
            return
        refs = [link.ref for link in entry.depends_on]
        if _with_depends(pr.body, refs, entry.dropped_refs) != pr.body:
            self.say(
                entry,
                f"PR #{entry.pr} is not a draft; Depends on lines left as they are",
            )

    def refresh(self, entry: WorktreeEntry, pr: PrState, tip: str) -> None:
        retitle = bool(entry.synced_title) and pr.title == entry.synced_title
        commits = self.commits(entry, tip)
        refreshed = refreshed_pr(
            pr.title,
            pr.body,
            commits,
            [link.ref for link in entry.depends_on],
            entry.dropped_refs,
            new_title=_wanted_title(entry, commits) if retitle else None,
            why=entry.why,
        )
        report = self.check_body(
            pr_template(self.repo, self.base), refreshed[1] if refreshed else pr.body
        )
        problem = (
            self.empty_message(entry, report.unfilled)
            if report.unfilled
            else f"it has a {_LEFTOVER_COMMENT}"
        )
        if report.problems:
            self.fail(entry, f"PR #{entry.pr} body left as it is, {problem}")
            return
        if refreshed is not None:
            edit_pr(self.repo, int(entry.pr or 0), *refreshed)
            self.say(entry, f"updated PR #{entry.pr} title and What")
            if retitle:
                entry = self.update(entry, synced_title=refreshed[0])
        self.update(entry, dropped_refs=())
