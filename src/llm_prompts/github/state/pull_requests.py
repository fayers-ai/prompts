"""State and conflict warnings for tracked pull requests."""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from llm_prompts.git.conflict.pending import pending_conflicts

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping
    from pathlib import Path

    from llm_prompts.git.worktrees import WorktreeEntry


class PrState(NamedTuple):
    """A PR as GitHub reports it right now."""

    state: str
    is_draft: bool
    head_sha: str
    title: str
    body: str
    head_ref: str = ""
    approved: bool = False
    queued: bool = False


def pending_warnings(
    repo: Path,
    base: str,
    entries: Iterable[WorktreeEntry],
    prs: Mapping[int, PrState],
    remote_head: Callable[[WorktreeEntry], str | None],
) -> Iterator[tuple[WorktreeEntry, str]]:
    """Yield warnings for open PR heads without fetching."""
    entries_by_number: dict[int, WorktreeEntry] = {}
    tips: list[tuple[int, str, str]] = []
    for entry in entries:
        if entry.pr is None:
            continue
        pr = prs.get(entry.pr)
        if (pr.state if pr else entry.pr_state) != "OPEN":
            continue
        tip = remote_head(entry) or (pr.head_sha if pr else "")
        if tip:
            entries_by_number[entry.pr] = entry
            tips.append((entry.pr, entry.branch, tip))
    for number, _, tip in tips:
        others = (other for other in tips if other[0] != number)
        if warning := pending_conflicts(repo, base, tip, others):
            yield entries_by_number[number], warning
