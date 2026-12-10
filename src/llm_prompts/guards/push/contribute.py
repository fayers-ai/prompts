"""Runs the shell push gates on a branch that `contribute` pushes itself."""

from __future__ import annotations

from pathlib import Path
import tempfile

from llm_prompts.config.settings import configured
from llm_prompts.git.main_sync import run_git
from llm_prompts.guards.quality_gate import quality_block
from llm_prompts.guards.receipts import gate_label

from .leak_names import leak_block


def branch_refspec(branch: str, name: str) -> str:
    """Return the refspec that pushes local ``branch`` to the remote branch ``name``."""
    return f"refs/heads/{branch}:refs/heads/{name}"


def push_block(
    repo: Path, tip: str, base: str, remote: str, refspec: str
) -> str | None:
    """Return the leak-name or quality block a push of ``refspec`` gets, else None.

    The quality gate reads ``tip`` in a linked worktree of ``repo``, so
    per-project settings still apply.
    """
    if leak := leak_block(repo, ["push", remote, refspec], remote):
        return leak
    if not configured("quality.agent_gate", repo):
        return None
    with tempfile.TemporaryDirectory(prefix="contribute-quality-") as scratch:
        checkout = Path(scratch) / repo.name
        run_git(repo, "worktree", "add", "--quiet", "--detach", str(checkout), tip)
        try:
            return quality_block(checkout, gate_label(repo), base)
        finally:
            run_git(repo, "worktree", "remove", "--force", str(checkout))
