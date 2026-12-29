"""Makes a ready PR a draft before a `git push` to its branch."""

from __future__ import annotations

import contextlib
import io
import subprocess
from typing import TYPE_CHECKING

from cline_hooks.core.plugin import HookResult

if TYPE_CHECKING:
    from pathlib import Path


def undraft_branch(toplevel: Path, branch: str) -> HookResult | None:
    """Make the ready PR on ``branch`` a draft: a note if done, a block if not."""
    from llm_prompts.common.exit_reason import ExitReason
    from llm_prompts.github import contribute
    from llm_prompts.github.unready import run_unready

    try:
        number = contribute._pr_number_of(toplevel, branch)
        if contribute._pr_view(toplevel, number, "isDraft")["isDraft"]:
            return None
    except ValueError:
        return None
    except (ExitReason, subprocess.CalledProcessError) as error:
        if getattr(error, "reason", "") == "no_github_remote":
            return None
        line = (
            contribute.first_stderr_line(error)
            if isinstance(error, subprocess.CalledProcessError)
            else ""
        )
        cause = f": {line}" if line else "."
        block = f"Not pushed: could not check the PR on {branch}{cause}"
        return HookResult(block=block)
    with contextlib.redirect_stdout(io.StringIO()):
        if run_unready(toplevel, number):
            return HookResult(block=f"Not pushed: PR #{number} stays ready.")
    note = (
        f"Before the push, made PR #{number} a draft."
        " Ready it again with contribute ready."
    )
    return HookResult(notes=[note])
