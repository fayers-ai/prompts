"""Collects every code-quality finding and blocks a push while the agent gate finds any."""

from __future__ import annotations

import logging
from pathlib import Path

from ..config.settings import configured
from ..git.main_sync import run_git
from .dupes.finder import duplicate_findings
from .qcache.findings import cached_findings
from .quality_eslint import eslint_findings
from .quality_limits import limit_findings
from .quality_ruff import ruff_findings
from .quality_tautology import tautology_findings
from .receipts import push_order

LOGGER = logging.getLogger(__name__)
MAX_LISTED = 10


def _merge_base(toplevel: Path, upstream: str) -> str:
    """Return the merge-base of HEAD and ``upstream``, else of the branch upstream or origin's default branch, "" where none resolves."""
    default = run_git(toplevel, "config", "init.defaultBranch").stdout.strip()
    upstream_ref = "@{upstream}"  # ruff: ignore[possibly-missing-f-string-prefix]
    for ref in (upstream, upstream_ref, f"origin/{default}"):
        base = run_git(toplevel, "merge-base", "HEAD", ref).stdout.strip()
        if base:
            return base
    return ""


def all_findings(
    cwd: str | Path,
    only: str | Path | None = None,
    base: str = "HEAD",
) -> list[str]:
    """Return the ruff, eslint, duplicate-code, size and tautological-test findings in the changed code of the repo at ``cwd``.

    Returns:
        The findings, reused from the last run on an unchanged tree.
    """
    return cached_findings(cwd, only, base, lambda: _compute(cwd, only, base))


def edit_findings(path: str | Path) -> list[str]:
    """Return the findings in the changed file at ``path``, without the duplicate-code checks, which read the whole repo."""
    parent = Path(path).parent
    return [
        *ruff_findings(parent, path, "HEAD"),
        *eslint_findings(parent, path, "HEAD"),
        *limit_findings(parent, path, "HEAD", duplicates=False),
        *tautology_findings(parent, path, "HEAD"),
    ]


def _compute(cwd: str | Path, only: str | Path | None, base: str) -> list[str]:
    """Return the findings of every check.

    Returns:
        The findings of each check, in order.
    """
    return [
        line
        for check in (
            ruff_findings,
            eslint_findings,
            duplicate_findings,
            limit_findings,
            tautology_findings,
        )
        for line in check(cwd, only, base)
    ]


def capped(findings: list[str]) -> list[str]:
    """Return the first ``MAX_LISTED`` findings plus a count of the rest."""
    rest = len(findings) - MAX_LISTED
    return [*findings[:MAX_LISTED], *([f"{rest} more"] if rest > 0 else [])]


def quality_block(
    toplevel: Path, gate: str, upstream: str = "origin/HEAD"
) -> str | None:
    """Return a block message ending with the order from ``gate`` where the agent gate is on and the changes since ``upstream`` have findings."""
    if not configured("quality.agent_gate", toplevel):
        return None
    base = _merge_base(toplevel, upstream)
    if not base:
        LOGGER.warning("No base branch found: checking only uncommitted changes")
    findings = all_findings(toplevel, base=base or "HEAD")
    if not findings:
        return None
    return "MUST fix these code-quality findings before git push:\n" + "\n".join(
        [*capped(findings), push_order(gate)]
    )
