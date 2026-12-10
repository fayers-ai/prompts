"""Collects every code-quality finding and blocks a push while the agent gate finds any."""

from __future__ import annotations

from pathlib import Path

from ..config.settings import configured
from ..git.main_sync import run_git
from .quality_eslint import eslint_findings
from .quality_limits import limit_findings
from .quality_ruff import ruff_findings
from .receipts import push_order

MAX_LISTED = 10


def all_findings(
    cwd: str | Path, only: str | Path | None = None, base: str = "HEAD"
) -> list[str]:
    """Return the ruff, eslint and size findings in the changed code of the repo at ``cwd``."""
    return [
        line
        for check in (ruff_findings, eslint_findings, limit_findings)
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
    base = run_git(toplevel, "merge-base", "HEAD", upstream).stdout.strip()
    findings = all_findings(toplevel, base=base or "HEAD")
    if not findings:
        return None
    return "MUST fix these code-quality findings before git push:\n" + "\n".join(
        [*capped(findings), push_order(gate)]
    )
