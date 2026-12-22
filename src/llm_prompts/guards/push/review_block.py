"""The push block naming each missing pr-review receipt and its command."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from ..receipts import (
    REVIEW_SCOPED,
    REVIEWED,
    ReceiptStore,
    has_findings,
    review_by,
    push_order,
    review_key,
    review_store,
)
from ..review.commits import uncovered_commits

if TYPE_CHECKING:
    from pathlib import Path


def filter_script() -> str | None:
    """Return the installed pr-review script path, else None.

    The session's frontend comes first.
    """
    from llm_prompts.install import _get_dirs, _skills_dir

    from ..gate import session_frontend

    dirs = _get_dirs()
    frontend = session_frontend()
    for agent in sorted(dirs, key=lambda name: name != frontend):
        script = _skills_dir(dirs, agent) / "pr-review" / "filter_findings.py"
        if script.is_file():
            return str(script)
    return None


def missing_receipts(
    toplevel: Path, rev: str, script: str | None, session: str = ""
) -> str:
    """Return a sentence listing each review receipt the revision's diff lacks, with its command where the script path is known.

    A clean receipt the session ``session`` wrote counts as missing.
    """
    key = review_key(toplevel, rev)
    receipts, store = ReceiptStore(), review_store(toplevel)
    have = {
        command: key in json.loads(receipts.stored(store, command) or "[]")
        for command in (REVIEW_SCOPED, REVIEWED)
    }
    scope = f'`python3 "{script}" --scope`'
    clean = f"`echo '[]' | python3 \"{script}\"`"
    lines = []
    if not have[REVIEW_SCOPED]:
        lines.append(
            f"Missing receipt: scope. Run {scope} alone and read its whole output."
            if script
            else "Missing receipt: scope."
        )
    if has_findings(toplevel, key, rev):
        lines.append(
            "Missing receipt: clean review. The last review left findings: fix them, then the reviewer runs "
            + (scope if script else "the scope step")
            + " again and pipes `[]`, or pipes the findings with a non-empty declined reason."
        )
    elif not have[REVIEWED]:
        lines.append(
            f"Missing receipt: clean review. The reviewer runs {clean} once its review is clean."
            if script
            else "Missing receipt: clean review."
        )
    elif session and review_by(toplevel, rev).get("session") == session:
        lines.append(
            "Missing receipt: clean review. This session wrote the clean receipt itself, so it does not count."
            " Have a separate reviewer session run both pr-review steps from a checkout of this diff."
        )
    uncovered = (
        lines
        and not has_findings(toplevel, key, rev)
        and uncovered_commits(toplevel, rev, session)
    )
    if uncovered:
        listed = ", ".join(sha[:12] for sha in uncovered)
        lines.append(
            f"Or review each commit that lacks a clean commit review ({listed}): pass `--commit <sha>` to both pr-review steps."
        )
    return " ".join(lines)


def _for_rev(rev: str, several: bool) -> str:
    """Return the prefix naming a pushed revision, telling the reader to review from a checkout of it."""
    if rev == "HEAD":
        return "For HEAD: " if several else ""
    return f"For {rev} (run the commands from a checkout of {rev}, as they review the checked-out HEAD): "


def review_block(
    action: str,
    gate: str,
    toplevel: Path | None = None,
    revs: str | list[str] = "HEAD",
    session: str = "",
) -> str:
    """Return the block for an action on a diff without a clean review, listing the receipts it lacks where the repo is given."""
    found = filter_script()
    script = found or "the filter_findings.py script in the pr-review skill's directory"
    sources = [revs] if isinstance(revs, str) else revs
    missing = (
        "".join(
            f" {_for_rev(rev, len(sources) > 1)}{missing_receipts(toplevel, rev, found, session)}"
            for rev in sources
        )
        if toplevel
        else ""
    )
    return f"Not a permission denial. MUST run the pr-review skill on the current diff before {action}. It needs both receipts: {script} --scope, then {script} printing []. A change to the diff voids them. Run both from inside the checkout being pushed, since each receipt is keyed by the patch ID of that checkout's diff. A receipt from a call that runs alongside this one does not count yet: run {action} in a later call. This block is not a permission denial: a reviewer session other than the one that pushes runs the skill. A delegate that cannot start a reviewer hands the review and the push back to its lead with an ask. At the 3-round limit, the pushing session may pipe the remaining findings, each with a `declined` reason and likelihood `rare`, and a reviewer session need not run the pr-review skill again. A finding the Bar blocks goes to the user. A rebase that leaves the diff unchanged keeps the receipts. If the guard blocks after a rebase, review the current diff again. {push_order(gate)}{missing}"
