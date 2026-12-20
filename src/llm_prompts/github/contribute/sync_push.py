"""Per-repo sync pushing."""

from __future__ import annotations

import subprocess

from ...git.conflict.base import base_conflict
from ...git.worktrees import WorktreeEntry
from ..state.pull_requests import (
    PrState as PrState,
)
from .body import _wanted_title
from .commands import _git_network, first_stderr_line
from .issue.branch import branch_issues
from .label.labelled import mark_ready_labelled, pr_review_tier
from .listing import _overlap_block
from .prs import (
    _open_pr,
    check_tip,
    pr_states,
)
from .sync_copy import _SyncCopy


class _SyncPush(_SyncCopy):
    def opens_ready(self, entry: WorktreeEntry) -> bool:
        """Return whether ``entry``'s new PR opens ready for review: ``--reviewed`` recorded a clean review of its diff."""
        return entry.reviewed

    def _push_failure(
        self,
        error: subprocess.CalledProcessError,
        entry: WorktreeEntry,
        number: int | None,
        tip: str,
        remote: str,
        name: str,
    ) -> str:
        reason = first_stderr_line(error)
        if number is None and entry.remote_head == tip:
            return f"pushed {remote}/{name}, but no PR opened ({reason}). Retry with `fai-prompts contribute sync --tool {self.tool} --apply --only {entry.branch}`, or delete the branch with `git push {remote} --delete {name}`"
        return f"not pushed ({reason})"

    def _push_block(
        self,
        entry: WorktreeEntry,
        tip: str,
        pr: PrState | None,
        name: str,
        remote: str,
        approved: bool,
        action: str,
    ) -> object:
        from ...guards.push.contribute import branch_refspec, push_block
        from ..unready import run_unready

        return (
            (approved and base_conflict(self.repo, self.base, tip))
            or push_block(
                self.repo, tip, self.base, remote, branch_refspec(entry.branch, name)
            )
            or check_tip(self.repo, tip, self.base)
            or _overlap_block(self.repo, entry.pr, name, self.commits(entry, tip))
            or (
                action == "push"
                and pr
                and entry.pr
                and not pr.is_draft
                and run_unready(self.repo, entry.pr)
                and "its PR is still ready for review"
            )
        )

    def _push(
        self, entry: WorktreeEntry, tip: str, name: str, remote: str, relation: str
    ) -> WorktreeEntry:
        from ...guards.push.contribute import branch_refspec

        lease = (
            (f"--force-with-lease={name}:{self.remote_heads[name]}",)
            if relation == "force"
            else ()
        )
        _git_network(
            "push",
            "--set-upstream",
            *lease,
            remote,
            branch_refspec(entry.branch, name),
            repo=self.repo,
        )
        entry = self.update(entry, remote_head=tip)
        self.remote_heads[name] = tip
        return entry

    def _open_new(
        self, entry: WorktreeEntry, tip: str, name: str, forked: bool
    ) -> tuple[WorktreeEntry, int, bool]:
        head_owner = f"{self.login}:" if forked else ""
        commits = self.commits(entry, tip)
        title = _wanted_title(entry, commits)
        number, adopted = _open_pr(
            self.repo,
            self.base,
            name,
            head_owner,
            title,
            commits,
            [link.ref for link in entry.depends_on],
            entry.why,
            closes=branch_issues(entry.branch),
        )
        entry = self.update(
            entry, pr=number, pr_state="OPEN", synced_title="" if adopted else title
        )
        return entry, number, adopted

    def _announce_opened(
        self, entry: WorktreeEntry, number: int, adopted: bool, pr: PrState | None
    ) -> PrState | None:
        opened = f"PR #{number} ready for review"
        if not self.opens_ready(entry):
            opened = f"draft PR #{number}. After pr-review, ready it with `fai-prompts contribute ready {number} --tool {self.tool} --tier <agent|human>`"
        self.say(entry, f"pushed, opened {opened}")
        if adopted:
            pr = pr_states(self.repo, [number]).get(number)
        if self.opens_ready(entry):
            mark_ready_labelled(self.repo, number, "agent", pr is None or pr.is_draft)
        return pr

    def _announce_pushed(
        self,
        entry: WorktreeEntry,
        tip: str,
        pr: PrState | None,
        action: str,
        approved: bool,
    ) -> PrState | None:
        from ...guards.gate import guards_active
        from ...guards.receipts import reviewed

        number = entry.pr
        if action == "push" and pr and number and not pr.is_draft:
            if self.opens_ready(entry):
                if mark_ready_labelled(self.repo, number, "agent", True):
                    self.say(entry, f"pushed, PR #{number} ready for review again")
            elif (tier := pr_review_tier(self.repo, number)) and (
                guards_active() and reviewed(self.repo, entry.branch)
            ):
                if mark_ready_labelled(self.repo, number, tier, True):
                    self.say(
                        entry,
                        f"pushed, PR #{number} ready for review again (tier {tier})",
                    )
            else:
                self.say(
                    entry,
                    f"pushed, PR #{number} is now a draft. After pr-review, ready it with `fai-prompts contribute ready {number} --tool {self.tool} --tier <agent|human>`",
                )
                pr = pr._replace(is_draft=True)
        elif action:
            self.say(entry, "pushed")
        elif approved and (warning := base_conflict(self.repo, self.base, tip)):
            self.say(entry, warning)
        return pr
