"""`fai-prompts contribute ready --wait`: take a pull request through size, review, main sync and ready."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import cast

from fai_core import Frontend, ToolRole
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi

from ..benchmark.agents import AGENTS
from ..benchmark.agents.adapter import ModelNotSet
from ..benchmark.scenarios.checks.judge import (
    JudgeMissing,
    judge_harness,
    require_judge,
)
from ..benchmark.types import Agent
from ..common import telemetry
from ..git.network import run_with_retries
from ..guards.receipts import add_clean_review, review_key
from ..size import guard as size_guard
from . import api as github_api
from .review.brief import brief
from .review.context import review_context
from .review.verdict import deferred_count, is_clean
from .contribute import (
    checkouts,
    contribute_branch,
    first_stderr_line,
    run_ready,
    run_update,
)


def _gh(repo: Path, *args: str) -> str:
    """Run a ``gh`` command in ``repo`` and return its stdout."""
    return run_with_retries(
        ["gh", *args], cwd=repo, capture_output=True, text=True, check=True
    ).stdout


MAX_FIX_ROUNDS = 5
MAX_MAIN_MOVES = 5
REBASE_ATTEMPTS = 3
HEAD_REMOTE = "origin"
AGENT_TIMEOUT_S = 1800
_REVIEWER_ROLES = (ToolRole.READ, ToolRole.SEARCH, ToolRole.FIND)
_FIXER_ROLES = (
    ToolRole.READ,
    ToolRole.EDIT,
    ToolRole.WRITE,
    ToolRole.SEARCH,
    ToolRole.FIND,
)


def _tool_args(
    frontend: type[Frontend], roles: tuple[ToolRole, ...], *, headless: bool
) -> list[str]:
    """Return the CLI arguments that limit a headless run of ``frontend`` to the tools of ``roles``."""
    cli = frontend.cli()
    return [
        cast("str", cli.tools_flag),
        ",".join(frontend.native_tools[role] for role in roles),
        *(cli.headless_flags if headless else ()),
    ]


FIXER_TOOLS: dict[Agent, list[str]] = {
    frontend.cli().binary: _tool_args(frontend, _FIXER_ROLES, headless=True)
    for frontend in (Pi, ClaudeCode)
}
REVIEWER_TOOLS: dict[Agent, list[str]] = {
    frontend.cli().binary: _tool_args(frontend, _REVIEWER_ROLES, headless=False)
    for frontend in (Pi, ClaudeCode)
}
REVIEW_TASK = (
    "Review this PR. Report only medium and high findings. "
    "Report a finding only if the diff, a file you read, the PR text or a linked issue below shows it. "
    "Read each changed file whole, plus its callers, consumers and config, "
    "and check the diff against the intent in the PR text and any issue it links."
)
FIX_TASK = (
    "Fix these review findings in the working tree. Do not commit or push. "
    "Push back on a finding below the bar, with the reason, instead of changing code."
)


class AgentFailed(RuntimeError):
    """The review or fix agent exited with an error."""


class StaleCheckout(RuntimeError):
    """The worktree's HEAD is not the head of the PR on GitHub."""


class DirtyWorktree(RuntimeError):
    """The worktree has uncommitted changes the fixer could not be told apart from."""


def _ask(
    harness: Agent, system: str, prompt: str, cwd: Path, model: str, tools: list[str]
) -> str:
    """Run the agent with ``system`` and ``prompt`` in ``cwd`` and return its final reply."""
    agent = AGENTS[harness]
    done = subprocess.run(
        [*agent.judge_argv(system), "--model", model, *tools],
        input=prompt,
        env=agent.judge_env(model, AGENT_TIMEOUT_S),
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        timeout=AGENT_TIMEOUT_S,
    )
    reply = agent.parse(((0.0, line) for line in done.stdout.splitlines()), 0.0)
    if done.returncode or reply.error:
        raise AgentFailed(
            f"{harness} failed: {reply.error or done.stderr.strip()[:500]}"
        )
    return reply.final_text.strip()


def _git(path: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(path), *args],
        env={**os.environ, "GIT_SEQUENCE_EDITOR": "true"},
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def _pr_head(path: Path, number: int) -> str:
    """Return the head commit of PR ``number`` on GitHub."""
    view = json.loads(_gh(path, "pr", "view", str(number), "--json", "headRefOid"))
    return str(view["headRefOid"])


def _require_pr_head(path: Path, number: int) -> str:
    """Return the head commit of PR ``number``, raising StaleCheckout unless ``path``'s HEAD is that commit."""
    remote = _pr_head(path, number)
    local = _git(path, "rev-parse", "HEAD").strip()
    if local != remote:
        raise StaleCheckout(
            f"#{number}: {path} is at {local[:12]}, not the PR head {remote[:12]}. Pull or push first."
        )
    return remote


def _commit_fixes(path: Path, base: str) -> bool:
    """Fold the working tree's changes into the branch's tip commit, returning whether there were any."""
    if not _git(path, "status", "--porcelain").strip():
        return False
    _git(path, "add", "-A")
    _git(path, "commit", "--fixup=HEAD")
    _git(
        path,
        "rebase",
        "-i",
        "--autosquash",
        _git(path, "merge-base", "HEAD", base).strip(),
    )
    return True


def _fetch(path: Path, remote: str, ref: str) -> None:
    run_with_retries(
        ["git", "fetch", "--quiet", remote, ref],
        cwd=path,
        capture_output=True,
        text=True,
        check=True,
    )


def _fresh_tip(path: Path, base: str) -> str:
    """Fetch the remote-tracking ref ``base``, such as ``origin/main``, and return its commit."""
    remote, ref = base.split("/", 1)
    _fetch(path, remote, ref)
    return _git(path, "rev-parse", base).strip()


@contextmanager
def _pr_checkout(repo: Path, branch: str, linked: Path | None) -> Generator[Path]:
    """Yield ``linked``, else ``repo`` when it is on ``branch``, else a temporary detached worktree at ``HEAD_REMOTE``'s ``branch``."""
    if linked is not None:
        yield linked
    elif _git(repo, "branch", "--show-current").strip() == branch:
        yield repo
    else:
        with tempfile.TemporaryDirectory(prefix="contribute-ready-") as scratch:
            work = Path(scratch) / "pr"
            _fetch(repo, HEAD_REMOTE, branch)
            _git(repo, "worktree", "prune")
            _git(
                repo,
                "worktree",
                "add",
                "--quiet",
                "--detach",
                str(work),
                f"{HEAD_REMOTE}/{branch}",
            )
            try:
                yield work
            finally:
                _git(repo, "worktree", "remove", "--force", str(work))


def _push(path: Path, branch: str) -> None:
    # shortcut: pushes to origin, so a PR from a fork is not supported. Use the remote of the PR's head when needed.
    _git(path, "push", "--force-with-lease", HEAD_REMOTE, f"HEAD:{branch}")


def _print_pushed(path: Path, number: int, branch: str, start: str) -> None:
    """Print the pushed fixes as ``git diff start HEAD``, streamed, warning when the diff fails."""
    print(f"#{number}: pushed these review fixes to {branch}:", flush=True)
    failed: int | OSError
    try:
        failed = subprocess.run(
            ["git", "-C", str(path), "diff", start, "HEAD"], check=False
        ).returncode
    except OSError as error:
        failed = error
    if failed:
        print(
            f"warning: could not show the diff from {start}: {failed}", file=sys.stderr
        )


_clock = time.monotonic


def review_and_fix(
    path: Path,
    number: int,
    branch: str,
    base: str,
    after_fix: Callable[[], bool],
) -> bool:
    """Review the branch in ``path``'s clean worktree, fixing it locally until the review is CLEAN or ``MAX_FIX_ROUNDS`` fixes are spent, and push the fixes only once ``after_fix`` passed and the review is CLEAN.

    Returns:
        Whether the review ended CLEAN.
    """
    if _git(path, "status", "--porcelain").strip():
        raise DirtyWorktree(
            f"{path} has uncommitted changes. Commit or stash them first."
        )
    start = _require_pr_head(path, number)
    harness = judge_harness("auto")
    agent = AGENTS[harness]
    review_brief = brief(path)
    context = review_context(_gh, path, number)
    findings = ""
    rounds = 0
    clean = False
    moves = 0
    started = _clock()
    marks: list[float] = []
    for round_number in range(MAX_FIX_ROUNDS + MAX_MAIN_MOVES + 1):
        marks.append(_clock())
        floor = _fresh_tip(path, base)
        diff = _git(path, "diff", f"{floor}...HEAD")
        earlier = f"\n\nEarlier findings:\n{findings}" if findings else ""
        findings = _ask(
            harness,
            review_brief,
            f"{REVIEW_TASK}\n\nPR #{number}: {context}{earlier}\n\nDiff:\n{diff}",
            path,
            agent.judge_model,
            REVIEWER_TOOLS[harness],
        )
        print(f"review round {round_number}:\n{findings}")
        clean = is_clean(findings)
        if clean or rounds == MAX_FIX_ROUNDS:
            break
        if moves < MAX_MAIN_MOVES and _fresh_tip(path, base) != floor:
            moves += 1
            print(f"{base} moved during the review, so it runs again")
            findings = ""
            continue
        _ask(
            harness,
            review_brief,
            f"{FIX_TASK}\n\nPR #{number}: {context}\n\nFindings:\n{findings}",
            path,
            agent.judge_model,
            FIXER_TOOLS[harness],
        )
        if not _commit_fixes(path, base):
            print("the fixer changed nothing")
            break
        rounds += 1
        if not after_fix():
            break
    if clean:
        add_clean_review(
            path, review_key(path), {"reviewer": f"{harness} {agent.judge_model}"}
        )
    if clean and rounds:
        _push(path, branch)
        _print_pushed(path, number, branch, start)
    elif rounds:
        print("the fixes are committed locally and not pushed")
    ended = _clock()
    telemetry.send_pr_review(
        rounds=rounds,
        clean=clean,
        deferred=deferred_count(findings),
        wall_s=ended - started,
        round_s=[
            end - begin for begin, end in zip(marks, [*marks[1:], ended], strict=True)
        ],
    )
    return clean


def _size_passes(checkout: Path, prefix: str) -> bool:
    """Print the size report for the prompts under ``prefix`` of ``checkout`` and return whether it passed, or pass when ``prefix`` is empty."""
    if not prefix:
        return True
    result = size_guard.check([checkout / prefix])
    print(result.report)
    return result.passed


def _review_and_rebase(
    repo: Path,
    path: Path,
    number: int,
    branch: str,
    remote: str,
    base: str,
    prefix: str,
) -> str | None:
    """Review PR ``number`` in ``path`` and rebase it onto ``base``, moving ``path`` to a head the rebase changed and reviewing it again up to ``REBASE_ATTEMPTS`` times, and return the reviewed head, or None after a step that stopped."""
    for _ in range(REBASE_ATTEMPTS):
        if not review_and_fix(
            path,
            number,
            branch,
            f"{remote}/{base}",
            lambda: _size_passes(path, prefix),
        ):
            print(f"#{number}: the review is not CLEAN")
            return None
        reviewed = _require_pr_head(path, number)
        if run_update(repo, True, (number,)):
            return None
        head = _pr_head(path, number)
        if head == reviewed:
            return reviewed
        _fetch(path, HEAD_REMOTE, branch)
        _git(path, "reset", "--quiet", "--keep", head)
    print(
        f"#{number}: the rebase onto main changed the PR head. Review it again before marking it ready."
    )
    return None


def run_pr(repo: Path, prefix: str, number: int, tier: str) -> int:
    """Check the size of PR ``number``'s prompts under ``prefix`` in the worktree on its branch, or with an empty ``prefix`` in ``repo`` or another checkout of the branch and skip the size check, review and fix it, rebase it onto main and mark it ready with its review tier, stopping at the first failing step."""
    try:
        view = json.loads(
            _gh(
                repo,
                "pr",
                "view",
                str(number),
                "--json",
                "state,headRefName,baseRefName",
            )
        )
        if view["state"] != "OPEN":
            print(f"#{number} is {view['state'].lower()}")
            return 1
        branch = view["headRefName"]
        linked = next(
            (
                c.path
                for c in checkouts(repo)
                if branch
                in {c.branch, contribute_branch(branch.split("/")[0], c.branch)}
            ),
            None,
        )
        if prefix and linked is None:
            print(f"#{number}: {branch} is not checked out in a worktree of {repo}")
            return 1
        require_judge("auto")
        remote = "upstream" if github_api.has_upstream(repo) else "origin"
        with _pr_checkout(repo, branch, linked) as path:
            if not _size_passes(path, prefix):
                return 1
            _fetch(path, remote, view["baseRefName"])
            reviewed = _review_and_rebase(
                repo, path, number, branch, remote, view["baseRefName"], prefix
            )
            if reviewed is None:
                return 1
    except subprocess.CalledProcessError as error:
        print(f"command failed: {first_stderr_line(error)}", file=sys.stderr)
        return 1
    except (
        JudgeMissing,
        ModelNotSet,
        AgentFailed,
        DirtyWorktree,
        StaleCheckout,
        subprocess.TimeoutExpired,
    ) as error:
        print(f"#{number}: {error}")
        return 1
    return run_ready(repo, number, tier)
