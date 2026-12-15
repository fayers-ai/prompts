"""Contribute commands for a PR in a GitHub repo outside the configured tools, such as the CI repo."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..common.exit_reason import ExitReason
from . import api as github_api

if TYPE_CHECKING:
    from collections.abc import Sequence

    from ..git.worktrees import WorktreeEntry
    from .contribute.open_queue import QueuedOpen
    from .contribute import BodyReport

READY_EXAMPLE = "fai-prompts contribute ready <number> --tool NAME --tier agent --wait"


def repo_slug(value: str) -> str:
    """Return ``value`` when it reads OWNER/NAME, else fail the argument."""
    owner, _, name = value.partition("/")
    if not owner or not name or "/" in name:
        raise argparse.ArgumentTypeError(f"{value!r} is not OWNER/NAME")
    return value


repo_parser = argparse.ArgumentParser(add_help=False)
repo_parser.add_argument(
    "--repo",
    type=repo_slug,
    metavar="OWNER/NAME",
    help="A GitHub repo outside the configured tools, such as the CI repo. "
    "Commands that need a checkout use the current directory.",
)


def add_pr_parsers(subparsers: Any, parents: list[argparse.ArgumentParser]) -> None:
    """Add ``contribute open`` and the hidden ``unready``.

    ``open`` opens a draft PR for the current branch of any repo. ``unready`` is the
    old name of ``contribute ready --undo``.
    """
    parser = subparsers.add_parser(
        "open",
        help="Push the current branch of the repo checked out here and open its draft PR "
        "from the repo's template. Needs a clean pr-review of the branch.",
    )
    parser.add_argument("--repo", type=repo_slug, required=True, metavar="OWNER/NAME")
    parser.add_argument("--why", required=True, help="The text under the PR's Why.")
    parser.add_argument(
        "--title", help="The PR title (default: the first commit's subject)."
    )
    parser.add_argument(
        "--closes",
        type=_issue_ref,
        action="append",
        default=[],
        metavar="N",
        help="An issue the PR closes, put under Issues as 'Closes #N'. Takes N, #N or owner/repo#N. Repeatable.",
    )
    unready = subparsers.add_parser("unready", parents=parents)
    unready.add_argument("numbers", type=int, nargs="+")
    unready.set_defaults(contribute_command="ready", undo=True, wait=False, tier=None)


def require_target(
    args: argparse.Namespace, parsers: dict[str, argparse.ArgumentParser]
) -> None:
    """Fail ``contribute ready`` and ``update --pr`` without exactly one of --tool and --repo.

    Also fail ``contribute ready`` without --tier or --undo, or with both --undo and --wait.
    """
    command = getattr(args, "contribute_command", None)
    if command == "ready" and not (args.tier or args.undo):
        parsers[command].error(
            f"ready needs --tier, or --undo. Example: {READY_EXAMPLE}"
        )
    if command == "ready" and args.undo and args.wait:
        parsers[command].error("--wait and --undo cannot be combined.")
    needs = command == "ready" or (command == "update" and args.numbers)
    flag = "--pr" if command == "update" else command
    if needs and args.tool is None and args.repo is None:
        parsers[args.contribute_command].error(
            f"{flag} requires --tool NAME or --repo OWNER/NAME."
        )
    if needs and args.tool is not None and args.repo is not None:
        parsers[args.contribute_command].error(
            f"{flag} takes --tool NAME or --repo OWNER/NAME, not both."
        )


def checkout_of(slug: str) -> Path:
    """Return the current directory when it is a checkout of ``slug``."""
    checkout = Path.cwd()
    found = "/".join(github_api.base_repo(checkout))
    if found.lower() != slug.lower():
        raise ExitReason(
            "no_github_remote", f"{checkout} is a checkout of {found}, not {slug}."
        )
    return checkout


_OPTIONAL_SECTIONS = ("Dependencies", "Issues")


def _template(checkout: Path, base: str) -> str:
    """Return the PR template on ``base``, or empty when it has none."""
    from . import contribute

    try:
        return contribute.pr_template(checkout, base)
    except contribute.PrBodyCheckError:
        return ""


def body_report(checkout: Path, base: str, template: str, body: str) -> BodyReport:
    """Check ``body`` with the PR body checker on ``base``, else against every non-optional ``template`` section."""
    from . import contribute

    read = contribute._base_reader(checkout, base)
    try:
        read(contribute._PR_LIMITS_PATH)
        read(contribute._PR_CHECKER_PATH)
    except contribute.PrBodyCheckError:
        filled = contribute._sections(body)
        return contribute.BodyReport(
            [
                heading
                for heading in contribute._sections(template)
                if heading not in _OPTIONAL_SECTIONS and not filled.get(heading)
            ],
            "<!--" in body,
        )
    return contribute.check_pr_body(read, template, body)


_ISSUE_REF = re.compile(r"(?:[\w.-]+/[\w.-]+)?#?\d+")


def _issue_ref(text: str) -> str:
    """Normalise ``N``, ``#N`` or ``owner/repo#N`` to ``#N`` or ``owner/repo#N``."""
    if not _ISSUE_REF.fullmatch(text) or ("/" in text and "#" not in text):
        raise argparse.ArgumentTypeError(f"invalid issue reference: {text!r}")
    return text if "/" in text else f"#{text.lstrip('#')}"


def _closes_line(ref: int | str) -> str:
    return f"Closes #{ref}" if isinstance(ref, int) else f"Closes {ref}"


def run_open(
    slug: str, why: str, title: str | None, closes: Sequence[int | str] = ()
) -> int:
    """Push the current branch of the ``slug`` checkout here and open its draft PR, unless a gate blocks it."""
    from .contribute.open_queue import QueuedOpen

    drain_open_queue()
    checkout = checkout_of(slug)
    return _open_branch(QueuedOpen(slug, str(checkout), "", why, title, tuple(closes)))[
        0
    ]


def drain_open_queue() -> None:
    """Open each branch the open-PR limit refused earlier, in record order, until one is refused again."""
    from . import contribute
    from .contribute import open_queue

    for item in open_queue.load():
        checkout = Path(item.checkout)
        if not checkout.is_dir() or (
            contribute._git("branch", "--show-current", repo=checkout) != item.branch
        ):
            open_queue.remove(item)
            continue
        code, queued = _open_branch(item, queue=False)
        if queued:
            return
        open_queue.remove(item)
        if code:
            print(
                f"open: dropped queued {item.branch}: it needs a new `contribute open`.",
                file=sys.stderr,
            )


def _open_branch(item: QueuedOpen, *, queue: bool = True) -> tuple[int, bool]:
    """Open the branch checked out at ``item.checkout``. Return the exit code and whether the limit refused it (queued when ``queue``)."""
    from . import contribute

    checkout, why, closes = Path(item.checkout), item.why, item.closes
    branch = contribute._git("branch", "--show-current", repo=checkout)
    base = contribute.base_ref(checkout)
    remote, default = base.split("/", 1)
    if branch in ("", default):
        print(f"open: check out a branch other than {default}.", file=sys.stderr)
        return 1, False
    contribute.fetch_base(checkout, remote)
    log = contribute._git(
        "log", "--reverse", "--format=%H%x09%s", f"{base}..HEAD", repo=checkout
    )
    commits = [
        contribute.Commit(sha, subject, ())
        for sha, _, subject in (line.partition("\t") for line in log.splitlines())
    ]
    if not commits:
        print(f"open: {branch} has no commits over {base}.", file=sys.stderr)
        return 1, False
    try:
        template = _template(checkout, base)
        body = contribute._fill_section(
            contribute.pr_body(template, commits, why=why),
            "Issues",
            "\n".join(_closes_line(ref) for ref in closes),
        )
        report = body_report(checkout, base, template, body)
    except contribute.PrBodyCheckError as error:
        print(f"open: {error}", file=sys.stderr)
        return 1, False
    limit = contribute._review_limit_block(checkout, branch)
    blocks = [
        *report.problems,
        _stacked_block(checkout, remote, base),
        contribute._review_block(checkout, branch),
        _push_gate_block(checkout, branch, base, remote),
        limit,
    ]
    if any(blocks):
        print(
            *(f"open: {block}" for block in blocks if block), sep="\n", file=sys.stderr
        )
        if limit and not any(blocks[:-1]):
            if queue:
                _queue_open(item._replace(branch=branch))
            return 1, True
        return 1, False
    return _publish(item, branch, base, commits, body), False


def _push_gate_block(checkout: Path, branch: str, base: str, remote: str) -> str | None:
    """Return the leak-name or code-quality block that a shell push of ``branch`` would get, else None."""
    from ..guards.push.contribute import branch_refspec, push_block
    from . import contribute

    return push_block(
        checkout,
        contribute._git("rev-parse", "HEAD", repo=checkout),
        base,
        remote,
        branch_refspec(branch, branch),
    )


def _stacked_block(checkout: Path, remote: str, base: str) -> str | None:
    """Return a block when the branch carries a commit of another open PR, else None.

    A dependent change waits for its base PR to merge. A failed read allows the open.
    """
    from ..git import main_sync

    try:
        head = main_sync._read(checkout, "rev-parse", "HEAD").strip()
        ours = main_sync._read(
            checkout, "log", "--no-merges", "--format=%at%x09%s", f"{base}..HEAD"
        ).splitlines()
        theirs = main_sync._open_pr_commits(checkout, remote, base)
    except (main_sync._Bail, OSError):
        return None
    stacked = {
        subject
        for line in ours
        for subject in [line.partition("\t")[2]]
        if any(c.head != head for c in theirs.get(main_sync._identity(line), []))
    }
    if not stacked:
        return None
    return (
        "the branch carries commits of another open PR: "
        + "; ".join(sorted(stacked))
        + ". Wait for that PR to merge, then rebase onto the main branch."
    )


def _publish(
    item: QueuedOpen,
    branch: str,
    base: str,
    commits: list[Any],
    body: str,
) -> int:
    """Push ``branch``, open its draft PR and record it. Return the exit code."""
    from ..guards.pr.undraft import undraft_branch
    from . import contribute

    checkout, why, title = Path(item.checkout), item.why, item.title
    drafted = undraft_branch(checkout, branch)
    if drafted:
        print(*(f"open: {note}" for note in drafted.notes), sep="\n")
    if drafted and drafted.block:
        print(f"open: {drafted.block}", file=sys.stderr)
        return 1
    contribute._git_network(
        "push",
        "--set-upstream",
        f"--force-with-lease={branch}",
        "origin",
        f"HEAD:{branch}",
        repo=checkout,
    )
    number, existed = contribute._open_pr(
        checkout,
        base,
        branch,
        "",
        title or contribute.pr_title(commits),
        commits,
        body=body,
    )
    print(f"#{number}: {'already open' if existed else 'opened as a draft'}")
    _record_opened(checkout, branch, number, why)
    return 0


def _queue_open(item: QueuedOpen) -> None:
    """Push the branch of ``item`` and record it, so a later ``contribute open`` opens it once the limit allows."""
    from . import contribute
    from .contribute import open_queue

    try:
        contribute._git_network(
            "push",
            "--set-upstream",
            f"--force-with-lease={item.branch}",
            "origin",
            f"HEAD:{item.branch}",
            repo=Path(item.checkout),
        )
    except subprocess.CalledProcessError as error:
        print(
            f"open: not pushed ({contribute.first_stderr_line(error)})",
            file=sys.stderr,
        )
    open_queue.enqueue(item)
    print(
        f"open: queued {item.branch}. The next `contribute open` opens it once the limit allows.",
        file=sys.stderr,
    )


def _record_opened(checkout: Path, branch: str, number: int, why: str) -> None:
    """Record ``branch`` with its open PR ``number``, so ``contribute sync`` knows it."""
    from ..git import worktrees
    from ..tools.auto_update import lock_wait
    from . import contribute

    common = contribute._git(
        "rev-parse", "--path-format=absolute", "--git-common-dir", repo=checkout
    )
    key = contribute._repo_key(Path(common).parent)
    entry = worktrees.WorktreeEntry(
        key,
        branch,
        str(checkout.resolve()),
        number,
        "OPEN",
        contribute._git("rev-parse", "HEAD", repo=checkout),
        ready=True,
        why=why,
    )
    path = worktrees.record_path()
    try:
        with worktrees.locked(path, lock_wait()):
            entries = worktrees.load_entries(path)
            worktrees.save_entries(path, _with_entry(entries, entry))
    except (worktrees.LockHeld, worktrees.CorruptRecord) as error:
        print(f"open: not recorded for sync: {error}", file=sys.stderr)


def _with_entry(
    entries: list[WorktreeEntry], new: WorktreeEntry
) -> list[WorktreeEntry]:
    """Return ``entries`` with ``new`` in place of its branch's entry, keeping that entry's other fields."""
    old = next(
        (e for e in entries if (e.repo, e.branch) == (new.repo, new.branch)), None
    )
    if old is None:
        return [*entries, new]
    merged = old._replace(
        path=new.path,
        pr=new.pr,
        pr_state=new.pr_state,
        remote_head=new.remote_head,
        ready=True,
    )
    return [merged if e is old else e for e in entries]
